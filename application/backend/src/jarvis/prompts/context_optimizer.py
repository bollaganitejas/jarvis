"""Lightweight context optimization: deduplication, turn summarization & response style budgeting."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from jarvis.core.types import Message, Role

RESPONSE_STYLE_INSTRUCTIONS: dict[str, str] = {
    "brief": (
        "Response style: BRIEF. Reply directly in 1-3 crisp sentences or tight bullets "
        "with zero filler unless clarification is requested."
    ),
    "normal": (
        "Response style: NORMAL. Give clear, concise, practical explanations without redundant padding."
    ),
    "detailed": (
        "Response style: DETAILED. Provide thorough, structured analysis with examples and edge cases."
    ),
}


@dataclass(slots=True)
class OptimizedContext:
    """Result of deterministic message context optimization."""

    messages: list[Message]
    original_tokens: int
    optimized_tokens: int
    compressed_turns: int
    deduplicated_blocks: int
    style: str = "normal"


def estimate_tokens(text: str) -> int:
    """Fast character/whitespace token estimate for context budgeting."""
    clean = (text or "").strip()
    if not clean:
        return 0
    return max(1, (len(clean) + 3) // 4)


def estimate_messages_tokens(messages: Sequence[Message]) -> int:
    """Estimate total tokens across a sequence of `Message` objects."""
    total = 0
    for msg in messages:
        total += 4 + estimate_tokens(msg.content)
        if msg.tool_calls:
            total += sum(estimate_tokens(str(tc.arguments)) + 8 for tc in msg.tool_calls)
    return total


def normalize_response_style(style: str | None, *, short_fallback: bool = False) -> str:
    """Normalize user-selected response length style (`brief` | `normal` | `detailed`)."""
    raw = (style or "").strip().lower()
    if raw in {"brief", "short", "concise", "terse"}:
        return "brief"
    if raw in {"detailed", "deep", "comprehensive", "verbose"}:
        return "detailed"
    if raw in {"normal", "default", "standard", "balanced"}:
        return "normal"
    return "brief" if short_fallback else "normal"


def _summarize_older_turns(turns: Sequence[Message], max_chars: int = 900) -> str:
    """Deterministically condense older conversation turns without an extra LLM round-trip."""
    lines: list[str] = ["[Earlier Conversation Summary]"]
    used = len(lines[0]) + 1
    for m in turns:
        role_tag = "User" if m.role == Role.USER else "Assistant" if m.role == Role.ASSISTANT else "Tool"
        snippet = " ".join((m.content or "").split())
        if not snippet:
            continue
        if len(snippet) > 140:
            snippet = snippet[:137] + "..."
        bullet = f"- {role_tag}: {snippet}"
        if used + len(bullet) + 1 > max_chars:
            lines.append(f"- ({len(turns) - len(lines) + 1} earlier turn(s) omitted for speed)")
            break
        lines.append(bullet)
        used += len(bullet) + 1
    return "\n".join(lines)


def optimize_messages(
    messages: Sequence[Message],
    *,
    max_context_tokens: int = 6000,
    keep_recent_turns: int = 8,
    response_style: str = "normal",
    include_style_hint: bool = True,
) -> OptimizedContext:
    """Deduplicate repeated system context and condense stale turns when over token budget."""
    raw_list = list(messages)
    original_tokens = estimate_messages_tokens(raw_list)
    style_norm = normalize_response_style(response_style)
    if not raw_list:
        return OptimizedContext(
            messages=[],
            original_tokens=0,
            optimized_tokens=0,
            compressed_turns=0,
            deduplicated_blocks=0,
            style=style_norm,
        )

    deduped: list[Message] = []
    seen_system_blocks: set[str] = set()
    deduplicated_blocks = 0

    for msg in raw_list:
        if msg.role == Role.SYSTEM:
            norm = " ".join(msg.content.split())
            if not norm:
                continue
            if norm in seen_system_blocks:
                deduplicated_blocks += 1
                continue
            seen_system_blocks.add(norm)
        deduped.append(msg)

    system_msgs = [m for m in deduped if m.role == Role.SYSTEM]
    convo_msgs = [m for m in deduped if m.role != Role.SYSTEM]

    # Inject style guidance only for brief/detailed modes to keep default prompts token-lean
    if include_style_hint and style_norm in {"brief", "detailed"}:
        style_text = RESPONSE_STYLE_INSTRUCTIONS[style_norm]
        if not any("Response style:" in m.content for m in system_msgs):
            if system_msgs:
                last_sys = system_msgs[-1]
                system_msgs[-1] = Message(
                    role=Role.SYSTEM,
                    content=f"{last_sys.content}\n\n{style_text}".strip(),
                    name=last_sys.name,
                )
            else:
                system_msgs.insert(0, Message(role=Role.SYSTEM, content=style_text))

    budget = max(512, int(max_context_tokens))
    current_tokens = estimate_messages_tokens(system_msgs) + estimate_messages_tokens(convo_msgs)
    compressed_turns = 0

    if current_tokens > budget and len(convo_msgs) > max(2, keep_recent_turns):
        split_idx = max(1, len(convo_msgs) - max(2, keep_recent_turns))
        older = convo_msgs[:split_idx]
        recent = convo_msgs[split_idx:]
        summary_text = _summarize_older_turns(older)
        compressed_turns = len(older)
        convo_msgs = [Message(role=Role.SYSTEM, content=summary_text), *recent]

    out = [*system_msgs, *convo_msgs]
    optimized_tokens = estimate_messages_tokens(out)
    return OptimizedContext(
        messages=out,
        original_tokens=original_tokens,
        optimized_tokens=optimized_tokens,
        compressed_turns=compressed_turns,
        deduplicated_blocks=deduplicated_blocks,
        style=style_norm,
    )

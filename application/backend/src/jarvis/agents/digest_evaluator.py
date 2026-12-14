"""Evidence-grounded DigestEvaluator for MorningDigestAgent (resolves upstream missing module defect F023)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass(slots=True)
class DigestEvaluation:
    """Quality assessment score and feedback returned by DigestEvaluator."""

    quality_score: float
    word_count: int
    has_markdown_artifacts: bool
    evidence_overlap_ratio: float
    feedback: str
    passed: bool
    details: dict[str, float] = field(default_factory=dict)


class DigestEvaluator:
    """Evaluates generated morning digests for length, clarity, and evidence grounding."""

    def __init__(self, *, max_words: int = 200, min_words: int = 20) -> None:
        self.max_words = max_words
        self.min_words = min_words

    def evaluate(self, digest_text: str, *, source_evidence: list[str]) -> DigestEvaluation:
        words = re.findall(r"\b\w+\b", digest_text)
        wc = len(words)
        has_md = bool(re.search(r"(\*\*|__|```|^#+\s|\[[^\]]+\]\([^)]+\))", digest_text, flags=re.MULTILINE))

        # Check overlap between non-stopword digest terms and supplied connector evidence
        evidence_tokens = {
            tok.lower() for chunk in source_evidence for tok in re.findall(r"\b[a-zA-Z0-9]{4,}\b", chunk)
        }
        digest_content_tokens = [tok.lower() for tok in re.findall(r"\b[a-zA-Z0-9]{4,}\b", digest_text)]
        if not evidence_tokens or not digest_content_tokens:
            overlap = 1.0 if not evidence_tokens and wc <= 40 else 0.0
        else:
            hits = sum(1 for tok in digest_content_tokens if tok in evidence_tokens)
            overlap = round(hits / len(digest_content_tokens), 4)

        score = 1.0
        notes: list[str] = []
        if wc > self.max_words:
            score -= 0.25
            notes.append(f"Exceeds {self.max_words}-word spoken limit ({wc} words).")
        elif wc < self.min_words and source_evidence:
            score -= 0.2
            notes.append(f"Too terse ({wc} words) given available sources.")

        if has_md:
            score -= 0.25
            notes.append("Contains raw markdown formatting unsuitable for TTS playback.")

        if evidence_tokens and overlap < 0.2:
            score -= 0.35
            notes.append(f"Low evidence grounding ratio ({overlap:.2f}).")

        score = max(0.0, min(1.0, round(score, 4)))
        if not notes:
            notes.append("Grounded, concise, and clean for spoken delivery.")

        return DigestEvaluation(
            quality_score=score,
            word_count=wc,
            has_markdown_artifacts=has_md,
            evidence_overlap_ratio=overlap,
            feedback=" ".join(notes),
            passed=score >= 0.6,
            details={"word_count": float(wc), "overlap": overlap},
        )

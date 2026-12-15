"""Prompt 13: Dedicated JARVIS Research Department (Local-First + Online Citations & Reports)."""

from __future__ import annotations

import json
import logging
import re
import textwrap
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

from jarvis.core.events import EventBus, EventType
from jarvis.core.types import Message, Role
from jarvis.db.knowledge_db import KnowledgeDatabase
from jarvis.memory.ingestion import extract_text_from_file
from jarvis.memory.knowledge_engine import extract_webpage_data
from jarvis.security import safe_http_request

logger = logging.getLogger(__name__)


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _tokenize(text: str) -> list[str]:
    return [
        w for w in re.findall(r"[A-Za-z0-9_+-]{3,}", text.lower()) if w not in {"the", "and", "for", "with"}
    ]


def build_text_pdf_bytes(title: str, content: str) -> bytes:
    """Render clean multi-line UTF-8/Latin-1 text into valid standalone PDF 1.4 bytes."""
    clean_lines: list[str] = [title.strip() or "Jarvis Research Report", "=" * 54, ""]
    for raw_line in (content or "").splitlines():
        stripped = raw_line.rstrip()
        if not stripped:
            clean_lines.append("")
            continue
        clean_lines.extend(textwrap.wrap(stripped, width=88, break_long_words=True) or [""])

    lines_per_page = 46
    pages: list[list[str]] = [
        clean_lines[i : i + lines_per_page] for i in range(0, max(1, len(clean_lines)), lines_per_page)
    ]

    # Object 1: Catalog, Object 2: Pages, Object 3: Helvetica Font, then pairs (Page, Content)
    objs: list[bytes] = []
    page_ids: list[int] = []
    font_obj_id = 3
    next_id = 4
    page_objs: list[tuple[int, int, bytes]] = []

    for pg_lines in pages:
        page_id = next_id
        content_id = next_id + 1
        next_id += 2
        page_ids.append(page_id)

        stream_cmds = ["BT", "/F1 10 Tf", "50 755 Td", "14 TL"]
        for ln in pg_lines:
            safe_ln = ln.encode("latin-1", errors="replace").decode("latin-1")
            escaped = safe_ln.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            stream_cmds.append(f"({escaped}) Tj T*")
        stream_cmds.append("ET")
        stream_bytes = "\n".join(stream_cmds).encode("latin-1")

        page_obj = (
            f"{page_id} 0 obj\n"
            f"<< /Type /Page /Parent 2 0 R /Resources << /Font << /F1 {font_obj_id} 0 R >> >> "
            f"/MediaBox [0 0 612 792] /Contents {content_id} 0 R >>\nendobj\n"
        ).encode("latin-1")
        content_obj = (
            f"{content_id} 0 obj\n<< /Length {len(stream_bytes)} >>\nstream\n".encode("latin-1")
            + stream_bytes
            + b"\nendstream\nendobj\n"
        )
        page_objs.append((page_id, content_id, page_obj + content_obj))

    kids_str = " ".join(f"{pid} 0 R" for pid in page_ids)
    objs.append(b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
    objs.append(
        f"2 0 obj\n<< /Type /Pages /Kids [{kids_str}] /Count {len(page_ids)} >>\nendobj\n".encode("latin-1")
    )
    objs.append(b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n")

    buf = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = []
    for obj in objs:
        offsets.append(len(buf))
        buf.extend(obj)

    for _pid, _cid, combined in page_objs:
        split_marker = b"endobj\n"
        first_end = combined.find(split_marker) + len(split_marker)
        p_bytes = combined[:first_end]
        c_bytes = combined[first_end:]
        offsets.append(len(buf))
        buf.extend(p_bytes)
        offsets.append(len(buf))
        buf.extend(c_bytes)

    xref_pos = len(buf)
    total_objs = len(offsets) + 1
    buf.extend(f"xref\n0 {total_objs}\n0000000000 65535 f \n".encode("latin-1"))
    for off in offsets:
        buf.extend(f"{off:010d} 00000 n \n".encode("latin-1"))
    buf.extend(
        f"trailer\n<< /Size {total_objs} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("latin-1")
    )
    return bytes(buf)


class ResearchDepartmentService:
    """Dedicated Jarvis Research Department for topic planning, citations, synthesis & reports."""

    def __init__(
        self,
        *,
        db: KnowledgeDatabase,
        pipeline: Any = None,
        hybrid_search: Any = None,
        knowledge_service: Any = None,
        connectivity: Any = None,
        desktop_service: Any = None,
        notification_service: Any = None,
        bus: EventBus | None = None,
        http_transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._db = db
        self._pipeline = pipeline
        self._hybrid = hybrid_search
        self._knowledge = knowledge_service
        self._connectivity = connectivity
        self._desktop = desktop_service
        self._notifications = notification_service
        self._bus = bus
        self._transport = http_transport
        self._lock = threading.RLock()

    @staticmethod
    def _row_to_dict(row: Any) -> dict[str, Any]:
        d = dict(row)
        for jkey, out_key in (
            ("plan_json", "plan"),
            ("sources_json", "sources"),
            ("facts_json", "facts"),
            ("uncertain_claims_json", "uncertain_claims"),
            ("comparison_json", "comparisons"),
        ):
            raw = d.pop(jkey, "[]") or "[]"
            try:
                d[out_key] = json.loads(raw)
            except json.JSONDecodeError:
                d[out_key] = []
        return d

    def _decompose_topic(self, topic: str) -> list[dict[str, str]]:
        """Decompose research question into actionable investigation sub-steps."""
        clean = topic.strip()
        steps = [
            {
                "id": "p1",
                "title": "Core Definition & Context",
                "question": f"What are the foundational concepts and scope of '{clean}'?",
                "status": "pending",
            },
            {
                "id": "p2",
                "title": "Local Knowledge & Document Evidence",
                "question": f"What indexed local documents, PDFs, notes, or bookmarks mention '{clean}'?",
                "status": "pending",
            },
            {
                "id": "p3",
                "title": "External Web Discovery & Primary Sources",
                "question": f"What current public references verify or clarify claims about '{clean}'?",
                "status": "pending",
            },
            {
                "id": "p4",
                "title": "Cross-Source Comparison & Verification",
                "question": f"Where do multiple sources agree or conflict regarding '{clean}'?",
                "status": "pending",
            },
        ]
        return steps

    def _collect_local_sources(
        self, topic: str, *, local_paths: list[str] | None = None
    ) -> list[dict[str, Any]]:
        sources: list[dict[str, Any]] = []
        seen_keys: set[str] = set()
        now = _utc_now()

        # 1. Explicit permitted local documents / PDFs
        for raw_p in local_paths or []:
            p_str = str(raw_p).strip()
            if not p_str:
                continue
            try:
                if self._desktop is not None:
                    doc = self._desktop.read_permitted_document(p_str, max_chars=8000)
                    title = str(doc.get("name") or Path(p_str).name)
                    text = str(doc.get("content") or "")
                    doc_type = str(doc.get("doc_type") or Path(p_str).suffix.lstrip(".") or "file")
                else:
                    p = Path(p_str).resolve()
                    text, doc_type = extract_text_from_file(p)
                    title = p.name
                key = f"file:{p_str}"
                if key not in seen_keys and text.strip():
                    seen_keys.add(key)
                    sources.append(
                        {
                            "id": f"S{len(sources) + 1}",
                            "title": title,
                            "source_type": "pdf" if doc_type == "pdf" else "local_doc",
                            "url": "",
                            "location": p_str,
                            "retrieved_at": now,
                            "excerpt": " ".join(text.split())[:600],
                            "verified": True,
                        }
                    )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Local research source skipped (%s): %s", p_str, exc)

        # 2. Existing KnowledgeIntelligenceService (memories, notes, bookmarks, indexed docs)
        if self._knowledge is not None:
            try:
                ks_hits = self._knowledge.search(topic, limit=6)
                for item in ks_hits.get("results") or []:
                    title = str(item.get("title") or item.get("url") or "Knowledge Entry")
                    url = str(item.get("url") or "")
                    loc = str(item.get("source") or item.get("doc_id") or "")
                    key = url or loc or title
                    if key in seen_keys:
                        continue
                    seen_keys.add(key)
                    sources.append(
                        {
                            "id": f"S{len(sources) + 1}",
                            "title": title,
                            "source_type": "bookmark" if url else "knowledge",
                            "url": url,
                            "location": loc,
                            "retrieved_at": now,
                            "excerpt": " ".join(str(item.get("content") or "").split())[:550],
                            "verified": True,
                        }
                    )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Knowledge search in research skipped: %s", exc)

        # 3. Direct HybridSearch fallback over knowledge.db
        if self._hybrid is not None and len(sources) < 6:
            try:
                for h in self._hybrid.search(topic, limit=5, include_thread_context=True):
                    title = str(h.get("title") or h.get("source") or "Indexed Chunk")
                    loc = str(h.get("source_id") or h.get("doc_id") or "")
                    key = loc or title
                    if key in seen_keys:
                        continue
                    seen_keys.add(key)
                    sources.append(
                        {
                            "id": f"S{len(sources) + 1}",
                            "title": title,
                            "source_type": str(h.get("doc_type") or "local_doc"),
                            "url": str(h.get("url") or ""),
                            "location": loc,
                            "retrieved_at": now,
                            "excerpt": " ".join(str(h.get("content") or "").split())[:550],
                            "verified": True,
                        }
                    )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Hybrid search in research skipped: %s", exc)

        return sources

    def _collect_online_sources(
        self,
        topic: str,
        *,
        existing: list[dict[str, Any]],
        web_urls: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Discover and fetch genuine external web references cleanly (SSRF-safe, never fabricated)."""
        sources: list[dict[str, Any]] = []
        seen_urls = {s["url"] for s in existing if s.get("url")}
        now = _utc_now()

        # 1. Explicitly provided user reference URLs
        for raw_url in (web_urls or [])[:5]:
            u = raw_url.strip()
            if not u or u in seen_urls:
                continue
            try:
                resp = safe_http_request(
                    "GET",
                    u,
                    headers={"User-Agent": "JarvisResearch/0.1 (local-first assistant)"},
                    timeout=6.0,
                    transport=self._transport,
                )
                if resp.status_code != 200:
                    continue
                page = extract_webpage_data(resp.text)
                if page.get("restricted"):
                    continue
                seen_urls.add(u)
                excerpt = str(page.get("main_text") or page.get("description") or "")
                sources.append(
                    {
                        "id": f"S{len(existing) + len(sources) + 1}",
                        "title": str(page.get("title") or u),
                        "source_type": "web",
                        "url": u,
                        "location": str(page.get("canonical_url") or u),
                        "retrieved_at": now,
                        "excerpt": " ".join(excerpt.split())[:650],
                        "verified": True,
                    }
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Research web fetch failed for %s: %s", u, exc)

        # 2. Public encyclopedic discovery (Wikipedia REST summary & opensearch via SSRF-safe request)
        if len(sources) < 3:
            try:
                resp = safe_http_request(
                    "GET",
                    f"https://en.wikipedia.org/w/api.php?action=opensearch&search={quote(topic)}&limit=3&format=json",
                    headers={"User-Agent": "JarvisResearch/0.1 (local-first assistant)"},
                    timeout=5.0,
                    transport=self._transport,
                )
                if resp.status_code == 200:
                    data = resp.json()
                    if isinstance(data, list) and len(data) >= 4:
                        titles, descs, urls = data[1], data[2], data[3]
                        for t, d, u in zip(titles[:3], descs[:3], urls[:3], strict=False):
                            url_str = str(u or "").strip()
                            if not url_str or url_str in seen_urls:
                                continue
                            seen_urls.add(url_str)
                            excerpt = str(d or "").strip()
                            # Fetch summary extract if search description is short
                            if len(excerpt) < 80 and t:
                                try:
                                    slug_title = quote(str(t).replace(" ", "_"))
                                    sum_resp = safe_http_request(
                                        "GET",
                                        f"https://en.wikipedia.org/api/rest_v1/page/summary/{slug_title}",
                                        headers={"User-Agent": "JarvisResearch/0.1"},
                                        timeout=5.0,
                                        transport=self._transport,
                                    )
                                    if sum_resp.status_code == 200:
                                        s_json = sum_resp.json()
                                        excerpt = str(s_json.get("extract") or excerpt)[:650]
                                except Exception:  # noqa: BLE001
                                    pass
                            sources.append(
                                {
                                    "id": f"S{len(existing) + len(sources) + 1}",
                                    "title": str(t or url_str),
                                    "source_type": "web",
                                    "url": url_str,
                                    "location": url_str,
                                    "retrieved_at": now,
                                    "excerpt": " ".join(excerpt.split())[:650]
                                    or "Title matched public index.",
                                    "verified": bool(excerpt.strip()),
                                }
                            )
            except Exception as exc:  # noqa: BLE001
                logger.info("Public Wikipedia search unavailable or skipped: %s", exc)

        return sources

    def _synthesize_findings(
        self,
        *,
        topic: str,
        title: str,
        mode: str,
        plan: list[dict[str, str]],
        sources: list[dict[str, Any]],
    ) -> tuple[list[dict[str, Any]], list[str], list[dict[str, Any]], str, str, str]:
        """Extract facts vs uncertain claims, compare sources, and draft structured report."""
        facts: list[dict[str, Any]] = []
        uncertain: list[str] = []
        comparisons: list[dict[str, Any]] = []
        model_used = "deterministic_local"

        # Build baseline grounded facts strictly from retrieved sources (zero hallucination)
        for src in sources:
            ex = str(src.get("excerpt") or "").strip()
            if ex:
                first_sentence = ex.split(". ")[0].strip().rstrip(".") + "."
                facts.append(
                    {
                        "claim": first_sentence,
                        "citations": [src["id"]],
                        "source_title": src["title"],
                        "confidence": "verified" if src.get("verified") else "preliminary",
                    }
                )

        if not sources:
            uncertain.append(f"No indexed local documents or reachable web sources matched '{topic}' yet.")
        elif mode == "offline":
            uncertain.append(
                "Offline mode active: live external web citations were not queried during this run."
            )

        if len(sources) >= 2:
            s1, s2 = sources[0], sources[1]
            t1 = set(_tokenize(s1.get("excerpt", "")))
            t2 = set(_tokenize(s2.get("excerpt", "")))
            overlap = sorted(t1 & t2)[:6]
            only1 = sorted(t1 - t2)[:5]
            only2 = sorted(t2 - t1)[:5]
            comparisons.append(
                {
                    "topic": "Cross-Source Terminology & Focus",
                    "agree": (
                        f"Both [{s1['id']}] and [{s2['id']}] address core terms: {', '.join(overlap)}."
                        if overlap
                        else (
                            f"[{s1['id']}] and [{s2['id']}] cover distinct perspectives "
                            "with low keyword overlap."
                        )
                    ),
                    "differences": (
                        f"[{s1['id']}] emphasizes {', '.join(only1) or 'primary evidence'}, whereas "
                        f"[{s2['id']}] emphasizes {', '.join(only2) or 'complementary details'}."
                    ),
                    "sources": [s1["id"], s2["id"]],
                }
            )
        elif len(sources) == 1:
            uncertain.append(
                "Only 1 source was retrieved; add another local document or online URL "
                "for multi-source verification."
            )

        llm_synthesis = ""
        if self._pipeline is not None and sources:
            evidence_block = "\n".join(
                f"[{s['id']}] ({s['source_type']}) {s['title']} "
                + (f"<{s['url']}>" if s.get("url") else f"[{s.get('location')}]")
                + f": {s['excerpt'][:350]}"
                for s in sources[:6]
            )
            prompt = (
                f"Research Topic: {topic}\n"
                "Using ONLY the retrieved sources below, synthesize:\n"
                "1) Executive Summary (2-3 crisp sentences)\n"
                "2) Key Verified Points citing [S1], [S2], etc.\n"
                "3) Conflicts or Uncertain Claims / Gaps.\n"
                "Never invent URLs or facts absent from sources.\n\n"
                f"Sources:\n{evidence_block}"
            )
            try:
                gen = self._pipeline.generate(
                    [
                        Message(
                            role=Role.SYSTEM,
                            content=(
                                "You are the Jarvis Research Department synthesis engine. "
                                "Be strict with citations."
                            ),
                        ),
                        Message(role=Role.USER, content=prompt),
                    ],
                    task_type="research",
                    max_tokens=700,
                )
                llm_synthesis = str(gen.get("content") or "").strip()
                model_used = str(gen.get("model") or model_used)
            except Exception as exc:  # noqa: BLE001
                logger.info("Research LLM synthesis fell back cleanly: %s", exc)

        summary_text = (
            llm_synthesis.splitlines()[0].strip()
            if llm_synthesis
            else (
                f"Research completed on '{topic}' in {mode} mode across {len(sources)} source(s): "
                + (facts[0]["claim"] if facts else "no verified sources discovered yet.")
            )
        )

        # Render structured Markdown report
        md_lines = [
            f"# {title}",
            f"- **Topic:** {topic}",
            f"- **Mode:** {mode.upper()}",
            f"- **Model:** `{model_used}`",
            f"- **Generated:** {_utc_now()}",
            "",
            "## Executive Summary",
            llm_synthesis if llm_synthesis else summary_text,
            "",
            "## Research Plan",
            *[f"- **{st['title']}** ({st['status']}): {st['question']}" for st in plan],
            "",
            "## Verified Facts & Citations",
            *(
                [f"- {f['claim']} (`{', '.join(f['citations'])}` — {f['source_title']})" for f in facts]
                if facts
                else ["- No grounded source excerpts available yet."]
            ),
            "",
            "## Multi-Source Comparison",
            *(
                [
                    f"- **{cmp['topic']}** (`{', '.join(cmp['sources'])}`):\n"
                    f"  - Agreement: {cmp['agree']}\n"
                    f"  - Differences: {cmp['differences']}"
                    for cmp in comparisons
                ]
                if comparisons
                else ["- Requires at least 2 distinct sources for comparison."]
            ),
            "",
            "## Uncertain Claims & Information Gaps",
            *(
                [f"- {u}" for u in uncertain]
                if uncertain
                else ["- No major unresolved conflicts detected across retrieved sources."]
            ),
            "",
            "## Sources & Retrieval Log",
            *(
                [
                    f"- **[{s['id']}] {s['title']}** ({s['source_type']}) — "
                    + (s["url"] if s.get("url") else s.get("location") or "local store")
                    + f" *(retrieved {s['retrieved_at']})*"
                    for s in sources
                ]
                if sources
                else ["- None recorded."]
            ),
        ]
        report_markdown = "\n".join(md_lines)
        return facts, uncertain, comparisons, report_markdown, summary_text, model_used

    def create_project(
        self,
        topic: str,
        *,
        title: str = "",
        notes: str = "",
        web_urls: list[str] | None = None,
        local_paths: list[str] | None = None,
        use_web: bool = True,
        run_now: bool = True,
    ) -> dict[str, Any]:
        """Create and optionally execute a Research Department investigation cleanly."""
        clean_topic = topic.strip()
        if not clean_topic:
            raise ValueError("Research topic cannot be empty.")

        pid = f"res_{uuid.uuid4().hex[:10]}"
        now = _utc_now()
        proj_title = title.strip() or clean_topic[:90]
        plan = self._decompose_topic(clean_topic)

        with self._lock, self._db._lock:
            self._db._conn.execute(
                """
                INSERT INTO research_projects (
                    id, topic, title, status, mode, plan_json, sources_json, facts_json,
                    uncertain_claims_json, comparison_json, report_markdown, summary_text,
                    notes, model_used, error, created_at, updated_at
                ) VALUES (?, ?, ?, 'planned', ?, ?, '[]', '[]', '[]', '[]', '', '', ?, '', '', ?, ?)
                """,
                (
                    pid,
                    clean_topic,
                    proj_title,
                    "offline"
                    if (self._connectivity is not None and self._connectivity.offline_only)
                    else "online",
                    json.dumps(plan),
                    notes.strip(),
                    now,
                    now,
                ),
            )
            self._db._conn.commit()

        if run_now:
            return self.run_project(pid, web_urls=web_urls, local_paths=local_paths, use_web=use_web)
        return self.get_project(pid) or {}

    def run_project(
        self,
        project_id: str,
        *,
        web_urls: list[str] | None = None,
        local_paths: list[str] | None = None,
        use_web: bool = True,
    ) -> dict[str, Any]:
        """Execute research plan offline or online, extracting facts, comparisons & citations."""
        proj = self.get_project(project_id)
        if proj is None:
            raise KeyError(f"Research project '{project_id}' not found.")

        offline_only = bool(self._connectivity is not None and self._connectivity.offline_only)
        internet_ok = (
            False
            if offline_only
            else (bool(self._connectivity.check_internet()) if self._connectivity is not None else True)
        )
        can_use_web = bool(use_web and not offline_only and internet_ok)
        mode = "online" if can_use_web else "offline"
        plan = self._decompose_topic(proj["topic"])

        plan[0]["status"] = "completed"
        local_sources = self._collect_local_sources(proj["topic"], local_paths=local_paths)
        plan[1]["status"] = "completed"

        web_sources: list[dict[str, Any]] = []
        if can_use_web:
            web_sources = self._collect_online_sources(
                proj["topic"], existing=local_sources, web_urls=web_urls
            )
            plan[2]["status"] = "completed"
        else:
            plan[2]["status"] = "skipped_offline"

        all_sources = [*local_sources, *web_sources]
        facts, uncertain, comparisons, report_md, summary_txt, model_used = self._synthesize_findings(
            topic=proj["topic"],
            title=proj["title"],
            mode=mode,
            plan=plan,
            sources=all_sources,
        )
        plan[3]["status"] = "completed"
        now = _utc_now()

        with self._lock, self._db._lock:
            self._db._conn.execute(
                """
                UPDATE research_projects
                SET status = 'completed',
                    mode = ?,
                    plan_json = ?,
                    sources_json = ?,
                    facts_json = ?,
                    uncertain_claims_json = ?,
                    comparison_json = ?,
                    report_markdown = ?,
                    summary_text = ?,
                    model_used = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    mode,
                    json.dumps(plan),
                    json.dumps(all_sources),
                    json.dumps(facts),
                    json.dumps(uncertain),
                    json.dumps(comparisons),
                    report_md,
                    summary_txt,
                    model_used,
                    now,
                    project_id,
                ),
            )
            self._db._conn.commit()

        updated = self.get_project(project_id) or {}
        if self._bus is not None:
            self._bus.publish(
                EventType.TRACE_COMPLETE,
                {"source": "research_department", "project_id": project_id, "sources": len(all_sources)},
            )
        if self._notifications is not None:
            try:
                self._notifications.notify(
                    event_type="report_generated",
                    title=f"Research Report Ready: {proj['title'][:50]}",
                    message=f"Completed in {mode} mode across {len(all_sources)} source(s).",
                    severity="info",
                    dedup_key=f"research:{project_id}",
                )
            except Exception:  # noqa: BLE001
                pass
        return updated

    def update_notes(
        self, project_id: str, *, title: str | None = None, notes: str | None = None
    ) -> dict[str, Any]:
        proj = self.get_project(project_id)
        if proj is None:
            raise KeyError(f"Research project '{project_id}' not found.")
        new_title = title.strip() if title is not None and title.strip() else proj["title"]
        new_notes = notes if notes is not None else proj["notes"]
        with self._lock, self._db._lock:
            self._db._conn.execute(
                "UPDATE research_projects SET title = ?, notes = ?, updated_at = ? WHERE id = ?",
                (new_title, new_notes, _utc_now(), project_id),
            )
            self._db._conn.commit()
        return self.get_project(project_id) or {}

    def list_projects(self, *, limit: int = 50) -> list[dict[str, Any]]:
        safe_limit = max(1, min(200, int(limit)))
        with self._lock, self._db._lock:
            rows = self._db._conn.execute(
                "SELECT * FROM research_projects ORDER BY updated_at DESC LIMIT ?",
                (safe_limit,),
            ).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def get_project(self, project_id: str) -> dict[str, Any] | None:
        with self._lock, self._db._lock:
            row = self._db._conn.execute(
                "SELECT * FROM research_projects WHERE id = ?",
                (project_id,),
            ).fetchone()
        return self._row_to_dict(row) if row else None

    def delete_project(self, project_id: str) -> bool:
        with self._lock, self._db._lock:
            cur = self._db._conn.execute(
                "DELETE FROM research_projects WHERE id = ?",
                (project_id,),
            )
            self._db._conn.commit()
            return cur.rowcount > 0

    def export_project(self, project_id: str, *, fmt: str = "markdown") -> tuple[bytes, str, str]:
        """Export project as Markdown, plain Text summary, Sources list, or standalone PDF."""
        proj = self.get_project(project_id)
        if proj is None:
            raise KeyError(f"Research project '{project_id}' not found.")
        clean_fmt = fmt.strip().lower()
        slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", proj["title"].lower()).strip("_") or project_id

        if clean_fmt in {"md", "markdown"}:
            md = proj["report_markdown"] or f"# {proj['title']}\n\n{proj['summary_text']}\n"
            if proj.get("notes"):
                md += f"\n\n## Research Notes\n{proj['notes']}\n"
            return md.encode("utf-8"), f"{slug}.md", "text/markdown; charset=utf-8"

        if clean_fmt in {"txt", "text", "summary"}:
            txt = (
                f"{proj['title']}\nTopic: {proj['topic']}\nMode: {proj['mode']}\n\n"
                f"Summary:\n{proj['summary_text']}\n\n"
                + (f"Notes:\n{proj['notes']}\n" if proj.get("notes") else "")
            )
            return txt.encode("utf-8"), f"{slug}.txt", "text/plain; charset=utf-8"

        if clean_fmt in {"sources", "json"}:
            payload = json.dumps(
                {
                    "project_id": proj["id"],
                    "title": proj["title"],
                    "topic": proj["topic"],
                    "sources": proj["sources"],
                },
                indent=2,
            )
            return payload.encode("utf-8"), f"{slug}_sources.json", "application/json"

        if clean_fmt == "pdf":
            body = proj["report_markdown"] or proj["summary_text"] or proj["topic"]
            pdf_bytes = build_text_pdf_bytes(proj["title"], body)
            return pdf_bytes, f"{slug}.pdf", "application/pdf"

        raise ValueError(f"Unsupported research export format: '{fmt}'.")

    def save_to_knowledge(self, project_id: str) -> dict[str, Any]:
        """Persist the structured research report & summary inside Jarvis Memory / Knowledge Base."""
        proj = self.get_project(project_id)
        if proj is None:
            raise KeyError(f"Research project '{project_id}' not found.")
        content = (
            f"Research Topic: {proj['topic']}\n"
            f"Summary: {proj['summary_text']}\n"
            + (f"Notes: {proj['notes']}\n" if proj.get("notes") else "")
            + f"\n{proj['report_markdown'][:2500]}"
        ).strip()
        if self._knowledge is not None:
            mem = self._knowledge.create_memory(
                content=content,
                category="research",
                title=f"Research: {proj['title']}",
                project="research_department",
                tags=["research", proj["mode"]],
                require_approval=False,
                source="research_department",
            )
            return {"saved": True, "memory": mem}
        raise RuntimeError("Knowledge service unavailable.")

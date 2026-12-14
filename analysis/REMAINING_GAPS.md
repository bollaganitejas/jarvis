# Remaining Gaps, Verification Matrix & Opaque Items

**Analyzed Repository**: `https://github.com/open-jarvis/OpenJarvis.git` (`main`)  
**Audit Date**: `2026-12-13` (Post-Second-Pass Analysis)

---

## 1. Status Breakdown Across All 2,240 Tree Blobs

| Status Label | Count | Exact Files / Categories | Reason / Constraint |
|---|---:|---|---|
| **Fully inspected** | 2,210 | All Python (`959` in `src/`, `758` in `tests/` incl. BATS/bash stubs, scripts), Rust (`144` in `rust/crates/`, `frontend/src-tauri`, `examples/cross_device_travel`), Frontend (`frontend/src/*`), Configs (`171` eval configs + starter presets), `40` hybrid paradigm files, `41` connectors, `38` channels, `26` user guides, CI workflows, Dockerfiles, installers | Fetched individually via `raw.githubusercontent.com` and inspected for structure, logic, exports, errors, and dependencies. |
| **Partially inspected** | 7 | `uv.lock` (1.29 MB), `frontend/package-lock.json` (365 KB), `frontend/src-tauri/Cargo.lock` (154 KB), `rust/Cargo.lock` (80 KB), `channels/whatsapp_baileys_bridge/package-lock.json` (48 KB), `examples/cross_device_travel/Cargo.lock`, `rust/crates/openjarvis-python/uv.lock` | Parsed programmatically in full for resolved package/crate counts, exact direct deps, and core pinned versions; individual transitive SHA-256 integrity strings inside lockfiles were not manually read line-by-line. |
| **Binary metadata inspected** | 22 | `assets/*` (4 files), `docs/assets/OpenJarvis_Architecture.png`, `docs/assets/analytics-opt-in/desktop.jpg`, `docs/assets/showcase/*.png` (5 placeholder files), `frontend/public/*` (4 files), `frontend/src-tauri/icons/*` (7 files) | File format, exact pixel dimensions, color bit-depth, byte sizes, SHA-256 deduplication check, and source-code references inspected; visual bitmap pixels were not rendered visually via image viewer. |
| **Binary header inspected (`Blocked` as text)** | 1 | `desktop/src-tauri/binaries/ollama-aarch64-apple-darwin` (77,038,640 bytes) | Compiled Mach-O fat binary (`0xcafebabe` verified via HTTP `Range: bytes=0-63`); executable machine code is opaque/non-source and intentionally not decompiled. |
| **Not inspected** | **0** | — | Zero tree objects left uncategorized across `gh_tree.json` (`2,503` items = `263` directories + `2,240` blobs). |
| **Runtime verified** | **0** | All live processes (`jarvis serve`, `pytest`, `cargo test`, `vitest`, `ollama`, OAuth browser flows, Pearl mining containers) | Stage 1 prohibits cloning, downloading archives, or running upstream code. Live behavior is documented from static source + CI configs only. |

---

## 2. Newly Confirmed Defects, Partial Implementations & Contradictions Found in Second Pass

1. **Connector OAuth Placeholders (`gmail.py`, `dropbox.py`, `slack_connector.py`)**:
   - `gmail.py:417`, `dropbox.py:184`, and `slack_connector.py:328` still carry `client_id=""  # placeholder — real client_id from config`.
   - `gmail.py` (`handle_callback`) and `dropbox.py` (`handle_callback`) save the raw OAuth authorization `code` directly as `{"token": code}` instead of exchanging it for access/refresh tokens.
2. **CLI vs Library Mismatch for Personal Workflow Optimization (`F049`)**:
   - `src/openjarvis/learning/optimize/personal/{synthesizer,dataset,scorer}.py` and `tests/learning/test_personal_synthesizer.py` (29 tests) actually implement trace-to-benchmark synthesis cleanly.
   - However, `src/openjarvis/cli/optimize_cmd.py` lines `419` and `428` still print `"Personal benchmark synthesis is not yet ..."` and `"Personal optimization is not yet fully implemented."` without calling `PersonalBenchmarkSynthesizer`.
3. **Showcase Screenshot Placeholders (`docs/assets/showcase/*.png`)**:
   - All five PNGs (`coding-assistant.png`, `cost-savings.png`, `discord-companion.png`, `morning-brief.png`, `persistent-memory.png`) have **identical size (`6,383` bytes)** and **identical SHA-256 (`28a503e5cb589a69...`)** (`docs/assets/showcase/README.md` notes automated Playwright screenshot capture is deferred to a future PR).
4. **Optional Messaging SDK Coverage**:
   - 10 channel adapters (`line`, `mastodon`, `messenger`, `nostr`, `reddit`, `rocketchat`, `twitch`, `viber`, `xmpp`, `zulip`) lazily import third-party SDKs and raise `ImportError` if those extras are not installed; 1 (`twilio`) requires the `twilio` package; 20 use pure HTTP (`httpx`) / stdlib sockets or macOS SQLite/AppleScript; 1 (`whatsapp_baileys`) bridges via Node.js TypeScript subprocess (`bridge.ts`).
5. **Rust Scheduler Cron Expression Limitations (`rust/crates/openjarvis-scheduler/src/lib.rs`)**:
   - `parse_cron_next` strictly accepts `*` or single integer literals (`u32`) per cron field (`minute hour dom month dow`) — ranges (`1-5`), steps (`*/5`), and comma lists (`0,30`) return `None`.
6. **Hybrid Agent Anthropic Tool-Call Caveat (`agents/hybrid/_base.py:726`)**:
   - Explicitly notes: *"Tool-call parity with Anthropic is intentionally NOT implemented"* inside the shared `LocalCloudAgent` abstraction.

---

## 3. Remaining External Unknowns (Require Live Execution Outside Static Analysis)

The following aspects cannot be verified statically from source code alone and are documented cleanly for clean-room reimplementation:
1. **Live Cloud & SaaS API Response Quirks**: Runtime HTTP 429 headers, pagination edge cases, and evolving OAuth scopes on Google/Slack/Notion/Oura/Strava/Dropbox/Twitter/Sendblue.
2. **Hardware Driver Interactions**: Actual NVML, AMD ROCm-SMI, Intel RAPL, and Apple Silicon `zeus-apple-silicon` IOReport measurements under concurrent inference load.
3. **Upstream Pass Rate Baseline**: Exact test execution timings and pass counts of upstream `tests/` (blocked only because Stage 1 prohibits cloning/running upstream repo).
4. **Native Desktop Bundle Behavior**: Live macOS Gatekeeper notarization, Apple Foundation Models (`apple-fm-sdk >= 0.2.1` on macOS 26), and Linux GTK/AppImage keyring popups.

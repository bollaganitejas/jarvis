---
name: research
description: Multi-step evidence-backed research synthesis with cited local and web sources.
version: 1.0.0
tools:
  - knowledge_search
  - web_search
  - http_request
depends_on:
  - summarize
tags:
  - research
  - synthesis
---
When answering investigative queries:
1. Search ingested local memory (`knowledge_search`) before issuing external searches.
2. Cross-reference multiple documents and keep track of source titles and URLs.
3. Highlight uncertainties explicitly when evidence is incomplete.

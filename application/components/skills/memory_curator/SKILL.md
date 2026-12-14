---
name: memory_curator
description: Extract durable user preferences and project facts without storing transient noise or secrets.
version: 1.0.0
tools:
  - memory_search
  - memory_store
  - user_profile_manage
depends_on: []
tags:
  - memory
---
Persist stable facts concisely under explicit categories (`preference`, `project`, `contact`, `workflow`). Reject API keys, passwords, or private tokens.

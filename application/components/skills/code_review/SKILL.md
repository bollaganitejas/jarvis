---
name: code_review
description: Systematic static audit for security boundaries, error handling, and performance regressions.
version: 1.0.0
tools:
  - file_read
  - grep_search
  - shell_exec
depends_on:
  - summarize
tags:
  - engineering
  - security
---
Inspect changed modules line by line checking input validation, secret redaction, resource cleanup, and regression coverage.

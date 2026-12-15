# Autonomous Codebase Debugger & PR Reviewer (`pr-debugger-agent`)

An event-driven AI developer agent that automatically detects, diagnoses, patches, and verifies failing `pytest` test suites on GitHub Pull Requests before posting validated code fixes directly onto the PR.

---

## Architecture & Pipeline

```text
GitHub PR Event (opened / synchronize)
       │
       ▼  HMAC-SHA256 Verification
FastAPI Ingestion Server (app/main.py)
       │
       ▼  Async Job Enqueue
Redis + RQ Background Worker (app/queue/worker.py)
       │
       ▼  Isolated Container (--network none, 512MB RAM)
Docker Sandbox Runner (app/sandbox/docker_runner.py)
       │
       ├──▶ Tests Pass ──▶ Done
       │
       ▼  Tests Fail
Tree-sitter AST Extractor (app/parser/ast_extractor.py)
       │  Slices only failing functions & enclosing classes
       ▼
Gemini Self-Correction Loop (app/agent/loop.py — up to 3 attempts)
       │  Generates structured JSON unified diff ──▶ git apply ──▶ re-run pytest
       ▼
Automated GitHub PR Commenter (app/github_client/pr_commenter.py)
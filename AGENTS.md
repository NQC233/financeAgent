# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

个人财务核对机器人 (Personal Finance Reconciliation Bot) — a personal finance assistant that helps reconcile transactions between the 钱迹 (Qianji) app and external bill sources (WeChat Pay, Alipay, JD Baitiao, Meituan Monthly Pay).

- **Main ledger:** 钱迹 (Qianji)
- **External sources:** WeChat Pay CSV, Alipay CSV
- **Output:** Missing transaction CSV (importable into 钱迹), monthly financial report (Markdown)
- **Interaction:** QQ bot via AstrBot + NapCat

See `docs/requirement.md` for the full product specification.

## Planned Architecture

```
QQ / WeChat
  ↓
NapCat (IM adapter)
  ↓
AstrBot plugin (thin layer: receive files, send reminders, call backend)
  ↓
finance-core (Python + FastAPI) — core reconciliation logic
  ↓
PostgreSQL + file storage + LLM API
```

- **AstrBot plugin:** Handles messaging only — receives files, sends reminders, calls `finance-core` API, returns reports/CSV files.
- **finance-core:** FastAPI service with CSV parsing, transaction normalization, matching, missing-transaction detection, Qianji CSV generation, monthly report generation, LLM-powered summaries.
- **Database:** PostgreSQL for structured data (reconciliation tasks, transactions, match results, monthly reports, user config).
- **LLM:** OpenAI-compatible API (DeepSeek/Qwen/etc.) for monthly summaries, category suggestions, and financial literacy content. Core amount reconciliation is rule-based, not LLM-dependent.

## Tech Stack (Planned)

| Concern | Choice |
|---------|--------|
| Bot framework | AstrBot |
| QQ access | NapCat |
| Core service | Python + FastAPI |
| Database | PostgreSQL |
| File parsing | pandas / `csv` stdlib |
| Scheduling | APScheduler |
| Validation | Pydantic |
| Encryption | cryptography |
| Logging | loguru / structlog |
| Deployment | Docker Compose |
| LLM | OpenAI-compatible API |

## Development Conventions

- This project uses Claude Code skills extensively (`/brainstorming`, `/writing-plans`, `/executing-plans`, `/subagent-driven-development`, etc.). See `.agents/skills/` for all available skill definitions.
- Use `chinese-git-workflow` and `chinese-commit-conventions` for git operations — commit messages in Chinese.
- Use `verification-before-completion` before claiming any work is done.
- Worktree directory for isolated development: `.worktrees/` (already gitignored).

## Spec Coding Workflow

- Every small development stage must start with a written spec before implementation.
- Specs should be created under `docs/specs/` and follow `docs/spec-template.md`.
- A spec must define the goal, non-goals, input/output contracts, affected files, implementation notes, tests, and acceptance checklist.
- Do not implement a stage until the spec has been reviewed and accepted by the user.
- Implementation may be delegated to other agents, but they must follow the accepted spec and avoid unplanned scope expansion.
- Codex is responsible for reviewing and accepting implementation results against the spec.
- Only after review and verification pass should Codex mark the corresponding item complete in `docs/checklist.md`.
- Real personal bill files must never be committed. Commit only sanitized samples or structural fixtures.

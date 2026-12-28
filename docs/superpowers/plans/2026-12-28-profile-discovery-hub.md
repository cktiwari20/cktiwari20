# GitHub Profile Discovery Hub Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build an auto-updating GitHub Profile README (`cktiwari20/cktiwari20`) that refreshes daily with trending new AI projects, latest AI news, cool new sites/web apps, new games, and gaming news, plus a curated starter pack to train GitHub's Home feed.

**Architecture:** A single zero-dependency Python 3 standard-library script (`scripts/update_readme.py`) queries GitHub Search API, HN Algolia API, Steam/FreeToGame APIs, and public RSS/Atom feeds with per-source error isolation, then renders `README.md`. A daily GitHub Actions workflow (`.github/workflows/update-readme.yml`) runs unit tests, executes the updater, and commits changes to `README.md`.

**Tech Stack:** Python 3.12 (stdlib only: `urllib`, `xml.etree.ElementTree`, `json`, `html`, `unittest`), GitHub Actions.

**Spec:** Approved short design (`profile-discovery-hub-design.md`).

## Global Constraints
- Public repository `cktiwari20/cktiwari20` so GitHub renders `README.md` on `https://github.com/cktiwari20`.
- Zero third-party Python dependencies (stdlib only).
- Daily schedule at `30 2 * * *` UTC (8:00 AM IST) plus `workflow_dispatch`.
- Each dynamic section capped at 5–6 concise items; per-feed failures must degrade gracefully without failing the full update.

## Review Focus
- Malformed or non-UTF8 RSS/Atom XML from an external news feed must return `[]` without crashing.
- Markdown table/link breaking characters (`|`, `[`, `]`, `\n`, HTML entities/tags) in repo descriptions or news titles must be sanitized cleanly.
- Missing `url`, `homepage`, `description`, or `final_price` fields in API JSON must never raise `KeyError`/`TypeError`.
- If every source for a section fails or returns empty, `render_readme` must emit a clean fallback line rather than a broken Markdown table.
- GitHub Actions workflow must only commit when `README.md` actually changed (no empty commit failures).

---

### Task 1: Core Parsers, Sanitizers & Resilient Fetchers

**Files:**
- Create: `scripts/update_readme.py`
- Test: `tests/test_update_readme.py`

**Interfaces:**
- Produces:
  - `sanitize_md(text: str | None, max_len: int = 120) -> str`
  - `parse_rss_or_atom(xml_bytes: bytes, source: str, limit: int = 5) -> list[dict]`
  - `fetch_multi_rss(feeds: list[tuple[str, str]], per_feed: int = 3, total_limit: int = 6, fetcher=...) -> list[dict]`
  - `fetch_github_repos(query: str, limit: int = 6, require_homepage: bool = False, token: str | None = None, fetcher=...) -> list[dict]`
  - `fetch_hn_show_sites(limit: int = 6, fetcher=...) -> list[dict]`
  - `fetch_steam_new_releases(limit: int = 4, fetcher=...) -> list[dict]`
  - `fetch_freetogame_new(limit: int = 4, fetcher=...) -> list[dict]`

- [ ] **Step 1: Write failing unit tests in `tests/test_update_readme.py`** covering sanitization, RSS/Atom parsing, malformed XML, multi-feed fault tolerance & deduplication, GitHub search filtering, HN Show HN formatting, Steam & FreeToGame parsing, and README rendering/fallbacks.
- [ ] **Step 2: Run `python3 -m unittest discover -s tests -v`** and verify FAIL (`ModuleNotFoundError`).
- [ ] **Step 3: Implement `scripts/update_readme.py`** including all fetchers, `render_readme`, and CLI `main()`.
- [ ] **Step 4: Run `python3 -m unittest discover -s tests -v`** and verify all tests PASS.
- [ ] **Step 5: Run `python3 scripts/update_readme.py`** live and inspect generated `README.md` to confirm all 5 sections populate with real, clean, fresh links.

### Task 2: GitHub Actions Daily Automation & Live Verification

**Files:**
- Create: `.github/workflows/update-readme.yml`
- Modify: `README.md` (generated live output)

- [ ] **Step 1: Create `.github/workflows/update-readme.yml`** with `schedule: cron: '30 2 * * *'`, `workflow_dispatch`, `permissions: contents: write`, unit test step, updater step, and safe commit-if-changed step.
- [ ] **Step 2: Commit and push to `cktiwari20/cktiwari20`** (`main`).
- [ ] **Step 3: Trigger `gh workflow run update-readme.yml`** and verify the GitHub Actions run completes with `conclusion: success`.

# Changelog

All notable changes to this project will be documented here.

Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
versioning follows [SemVer](https://semver.org/).

## [Unreleased]

## [0.1.0] — 2026-05-25

Initial public release. Two layers shipped together:

### Techniques (one-shot)

- Six LLM techniques operating on cached document corpora:
  `hostile_review`, `ensemble`, `temporal_diff`, `triangulation`,
  `document_map`, `adversarial_interrogation`.
- `CachedCorpus` with 1-hour Anthropic prompt caching (ephemeral
  `cache_control`); ingests PDFs or text blocks.
- `AnthropicClient` wrapper with tenacity retry, JSON-repair retry loop,
  per-session usage tracking, dry-run mode.
- MCP server (`reverse-quant-mcp` entry point) exposing the six techniques as
  Claude Desktop prompts — usable without an Anthropic API key.
- CLI `reverse-quant` for case discovery / scaffolding / inspection.
- Case-driven structure under `cases/` — each investigation is a YAML file,
  not Python code. Worked example: `cases/jane_street_sebi_2025/`.
- Three notebooks: case runner (any case), Form ADV temporal diff (Form ADV
  evolution), minute-bar replication (synthetic NSE expiry-day analysis).
- EDGAR async client (10 req/s SEC-compliant limiter, on-disk caching) +
  13F / Form ADV Part 2A parsers.

### Monitoring (continuous-watch)

- Four working monitors with per-entity high-watermark cursors:
  - `EdgarMonitor` (live SEC, verified end-to-end against Berkshire 13F-HR)
  - `UsptoMonitor` (USPTO Patent Assignment Search)
  - `GithubMonitor` (GitHub commit search by author email domain)
  - `RegulatorPressMonitor` (SEC / SEBI / FCA / ESMA / BaFin RSS)
  - `PacerMonitor` — stub (PACER is paid; intentionally deferred)
- Five alert channels: stdout, JSON-lines file, Slack incoming webhook,
  email via Sendgrid or Postmark or a custom send-function, generic HTTP
  webhook. Per-(entity, event-type) sliding-window rate limiting.
- Pipeline: `Deduplicator` (SQLite-backed) → `triage_event` (Haiku-class) →
  `enrich_event` (ensemble × N hostile_review + document_map for large events
  + triangulation against the entity's recent history using the strongest
  *verified* claim from hostile_review — killshot if present, otherwise the
  first verified contradiction with verbatim quote + page ref; triangulation
  is skipped entirely when no verifiable claim survives, saving an LLM call
  per such event) → `AlertChannel.send`.
- **Anti-hallucination contract**: every quote that reaches an alert was
  produced by ≥⌈N/2⌉+1 ensemble runs AND verified against the source
  document via case-/whitespace-insensitive substring match. Failed-
  verification claims stay in the DB for audit but never ship.
- **Secret-redaction** on save: `sk-ant`, OpenAI, GitHub, AWS, Slack, JWT,
  PEM blocks, and Bearer headers are stripped from `raw_content` before
  persistence.
- **URL allowlist**: `EventRepository.save_event` refuses URLs whose host
  is not on `DEFAULT_ALLOWED_HOSTS`. Customize via constructor.
- **Cost-overrun circuit breaker** per UTC day; significant events still get
  triaged + persisted when budget is exhausted, only enrichment is skipped.
- **Triage prompt versioning**: `TRIAGE_PROMPT_VERSION` is stamped on every
  `TriageResult` and persisted; bump the constant on prompt edits and run
  the labeled regression suite in `tests/triage_fixtures.json`.
- **Ops surface** (`scripts/run_monitor.py --serve`): FastAPI app exposing
  `/health`, `/metrics` (Prometheus text), `/events`, `/alerts/{id}` (full
  provenance trace), `/budget`.
- **Deployment**: Dockerfile + k8s CronJob/Deployment/Service manifests
  under `deploy/`. APScheduler integration so the daemon mode is a single
  process. Alembic skeleton + `0001_initial.sql` for the Postgres migration.

### Tooling

- CI on GitHub Actions across Python 3.11 / 3.12 / 3.13 (ruff + mypy strict
  + pytest).
- 180 tests, all mocked — no real API or network calls in the suite.
- ruff clean, mypy `--strict` clean on 54 source files.

### Known limitations (P2; tracked in `docs/PRODUCTION_TODO.md`)

- PACER monitor is a stub (paid; deferred).
- SQLite → Postgres path is implemented but not yet validated on a live
  Postgres instance.
- k8s manifests in `deploy/` are not yet validated on a real cluster.
- Per-monitor volume baselines pending production data.

[Unreleased]: https://github.com/zostaff/reverse-research-funds/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/zostaff/reverse-research-funds/releases/tag/v0.1.0

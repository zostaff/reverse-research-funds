# Production TODO

The canonical "what's not done" list. Read this **before** you put any part of
the monitoring layer in front of real users / on a real box.

Last reviewed: 2026-05-22 (commit `b28fb30` on `feature/monitoring-layer`).

---

## Status legend

- **WORKS** — end-to-end against real systems, tested.
- **WORKS-MOCKED** — end-to-end with mocked LLM; needs a real `ANTHROPIC_API_KEY` to be useful.
- **STUB** — raises `NotImplementedError`; deliberate placeholder.
- **HACK** — works but the implementation should be replaced before scale.
- **MISSING** — not even started.

---

## What is actually working

| Component | Status | Notes |
|---|---|---|
| `techniques/*` (hostile_review, ensemble, temporal_diff, triangulation, document_map, adversarial) | WORKS | The original commit. Needs API key. |
| `corpus.CachedCorpus` (1h prompt cache) | WORKS | |
| `cost_calculator.estimate_corpus_cost`, `estimate_monitoring_cost` | WORKS | |
| `client.AnthropicClient` (retry, JSON repair, usage tracking, dry-run) | WORKS | |
| `cases/` + CLI (`reverse-quant {list/show/new/doctor}`) | WORKS | |
| `mcp_server` (Claude Desktop integration, no API key needed) | WORKS | Six prompts + 4 tools + 1 resource. |
| `edgar/EdgarClient` + `parse_13f_holdings` + `parse_adv_brochure_sections` | WORKS | Live-verified against Berkshire. |
| `monitors/EdgarMonitor` | WORKS | Live-verified: 4 real 13F-HR filings fetched with provenance. Caveat: SEC blocks some User-Agent formats — see [Hardening §1](#hardening). |
| `storage/` (SQLAlchemy v2 models, EventRepository, in-memory SQLite tests) | WORKS | |
| `provenance.verify_quote` + `EvidenceTrail` + `ConfidenceBreakdown` | WORKS | Substring-match verification catches fabricated quotes (tested). |
| `pipelines/triage_event` (Haiku-class) | WORKS-MOCKED | All tests mocked; needs API key for live triage. |
| `pipelines/enrich_event` (ensemble × N, consensus voting, quote verification) | WORKS-MOCKED | Same caveat. |
| `pipelines/Deduplicator` (SQLite-backed) | WORKS | |
| `pipelines/MonitoringOrchestrator.run_once()` | WORKS-MOCKED | End-to-end tested with stub monitor + fake LLM. |
| `alerts/StdoutChannel`, `alerts/FileChannel` | WORKS | |
| `scripts/seed_database.py` | WORKS | |
| `scripts/run_monitor.py --once` | WORKS-MOCKED | Live with real key would work; not invoked in CI. |
| `tracked_entities/registry` + seed YAML | WORKS | 4 entities seeded. |
| `notebooks/01_case_runner.ipynb`, `02_form_adv_temporal_diff`, `03_minute_bar_replication` | WORKS-MOCKED | `01` and `02` need API key for live runs; `03` is synthetic-only and fully runnable. |
| `notebooks/04_monitoring_demo.ipynb` | WORKS-MOCKED | Mocks LLM so it runs without a key. |
| CI (`.github/workflows/ci.yml`) | WORKS | Runs on 3.11/3.12/3.13. |

---

## What is stubbed (must implement before "real" production)

### Monitors — implementations (Phase C)

| Module | Status | Notes |
|---|---|---|
| `monitors/uspto_monitor.py` | ✅ **DONE (C)** | USPTO Assignment Search API; 1-req/sec throttled; events of type `patent_assignment`. |
| `monitors/regulator_press_monitor.py` | ✅ **DONE (C)** | RSS aggregator across SEC/SEBI/FCA/ESMA/BaFin via `feedparser`; alias-matched on title+summary. |
| `monitors/github_monitor.py` | ✅ **DONE (C)** | GitHub REST commit search via `author-email:@domain`; PAT optional but recommended for 5000/hr rate. |
| `monitors/pacer_monitor.py` | STUB (intentional) | PACER is paid per-page. Free alternative documented in docstring (CourtListener). Implement only if you actually need court-docket coverage. |

### Alert channels — implementations (Phase B)

| Module | Status | Notes |
|---|---|---|
| `alerts/slack_channel.py` | ✅ **DONE (B)** | Incoming-webhook POST with Block Kit body. Refuses non-`hooks.slack.com` URLs. |
| `alerts/email_channel.py` | ✅ **DONE (B)** | Sendgrid + Postmark APIs (no raw SMTP). `provider="custom"` + `send_fn=...` hook for SES. HTML renderer escapes input and refuses non-http(s) hrefs (XSS hardening). |
| `alerts/webhook_channel.py` | ✅ **DONE (B)** | Generic outbound POST with optional bearer + extra headers (PagerDuty / OpsGenie / Discord / internal). |

### Hardening (P1 — works but will break under load)

1. ✅ **DONE (A-1).** Per-CIK high-watermark cursor — `MonitorCursor` table, `EventRepository.{get,upsert}_cursor`, `EdgarMonitor` consumes it via the optional `repository=` constructor arg.

2. ✅ **DONE (A-1).** SEC User-Agent: `EdgarMonitor.__init__` raises ValueError on `noreply` / `users.noreply.github` substrings. README guidance still pending.

3. ✅ **DONE (E).** Backoff on 429/503: `monitors/_http_retry.py::get_with_backoff` — exponential + jitter, honors Retry-After and X-RateLimit-Reset. Wired into USPTO / GitHub / regulator-press monitors.

4. **SQLite single-writer**: works for prototype, blows up the moment a second process reads while the orchestrator writes. **Migrate to Postgres** before any deployment longer than a demo. The repository abstraction is already there — just swap the URL in `engine_from_url`.

5. ✅ **DONE (F).** Scheduler options:
    - `pipelines/scheduler.py::MonitoringScheduler` — APScheduler in-process (`--scheduler` flag)
    - `deploy/k8s-cronjob.yaml` — k8s CronJob firing `--once` every 10 min + long-lived Deployment for `/metrics` & `/health`
    - `deploy/Dockerfile` — non-root multi-stage image

6. ✅ **DONE (A-1).** PDF wrapping hack removed. `CachedCorpus` now supports `text_blocks=[...]` alongside `pdf_paths=[...]`. `enrichment.enrich_event` ingests raw event content directly as a text block — no truncation, no synthetic PDF.

7. ✅ **DONE (A-2).** Light-enrichment path: triage's `suggested_enrichment="light"` now triggers a single hostile_review run with no document_map. ~67% cheaper than the full path.

8. ✅ **DONE (A-2 + G + post-G refinement).** `document_map` runs for events with `len(raw_content) >= 2000`. `triangulate_claim` runs in enrichment when (a) ≥2 related events exist for the same `entity_id` within 180 days (via `EventRepository.related_events`) AND (b) consensus hostile_review produced a verifiable claim (killshot or a contradiction whose quote passed verification). When neither, triangulation is skipped — saves an LLM call and prevents triangulation against a placeholder.

9. ✅ **DONE (G).** Cursor support for non-EDGAR monitors. `monitors/_cursors.py::filter_by_cursor` is reused by USPTO (execution_date), GitHub (author_date), regulator-press (RSS published). Each monitor reads/writes its own cursor row.

### Observability (P1)

| Item | Why |
|---|---|
| ✅ **Prometheus metrics on each pipeline stage** (D) | `observability/metrics.py` exposes 10 series — per-source counters (polled / new / triaged / significant / enriched / budget-skipped / monitor errors) + per-channel alert delivery + cycle duration histogram + daily-spend gauge. `metrics_handler()` returns the text-format snapshot for any HTTP framework. OTEL migration is local to that module. |
| Alerting on **enrichment failures** (Claude API down, JSON parse failed) | Currently logged at WARN; no escalation. |
| Per-CIK / per-entity dashboards | Trivial once metrics exist. |
| ✅ **Cost-overrun circuit breaker** (A-2) | `MonitoringOrchestrator(daily_cost_cap_usd=...)`; tracked per UTC day; significant events still get triaged + persisted when budget is exhausted, only enrichment is skipped. |

### Schema migrations (P1)

| Item | Why |
|---|---|
| ✅ **Alembic setup** (D) | `alembic.ini`, `alembic/env.py`, `alembic/versions/0001_initial.py`. DB URL read from `$REVERSE_QUANT_DB_URL` so secrets stay out of `alembic.ini`. Postgres-ready: `alembic upgrade head` works against any SQLAlchemy URL. |
| Per-source / per-entity index tuning | Current indexes are minimal (source, hash, type). Profile and add as needed for the queries we run. |

### Security / abuse hygiene (P2)

| Item | Why |
|---|---|
| ✅ **Validate `source_url` against an allowlist** (A-1) | `EventRepository(allowed_source_hosts=...)`; default covers SEC/SEBI/FCA/ESMA/BaFin/USPTO/CourtListener/GitHub; raises `DisallowedSourceURLError`. |
| ✅ **Strip secrets from `raw_content`** (E) | `redaction.redact()` runs in `EventRepository.save_event`; catches Anthropic/OpenAI/GitHub/AWS/Slack tokens, JWTs, Bearer headers, PEM private keys. |
| ✅ **Rate-limit alerts per (entity_id, event_type)** (E) | `AlertRateLimiter` sliding-window; orchestrator silently drops alerts beyond cap, surfaces `alerts_rate_limited` in stats. |

### Documentation / DX (P2)

| Item | Why |
|---|---|
| ✅ **Sample `config.yaml` shipped** (A-1) | `config.example.yaml` at repo root with comments on each field. |
| ✅ **Per-monitor "what to expect" table** (H) | README Monitoring section has the per-monitor status + what-it-watches table. Volume baselines TODO — needs production data. |
| ✅ **Triage prompt versioning + regression suite** (H) | `TRIAGE_PROMPT_VERSION` constant, persisted on every `TriageResult` and `triage_results.triage_prompt_version` column. 6 labeled fixtures in `tests/triage_fixtures.json` exercised by `tests/test_phase_h.py`. |

---

## What NOT to do (anti-features)

- **Do not** expose a public HTTP API on the orchestrator without auth, even for "internal" use. The DB has full raw content of every fetched filing.
- **Do not** add a "real-time" framing anywhere in marketing copy. This is poll-based with rate-limited sources. Call it "near-real-time, poll-based".
- **Do not** ship without the cost-overrun circuit breaker once we have real LLM spend. A bug that triggers full enrichment on every event for a day = $$$ damage.
- **Do not** widen the `verify_quote` matcher to fuzzy / semantic match. The whole anti-hallucination story rests on it being strict. If a model can't be bothered to quote verbatim, its claim doesn't ship.

---

## Quick-start checklist for whoever does the productionizing

1. Read this file end-to-end.
2. Decide which monitors you actually need (don't implement all four if you only care about EDGAR + press).
3. Stand up Postgres; swap `engine_from_url("sqlite:///...")` → `engine_from_url("postgresql+psycopg://...")`.
4. Implement the alert channels you need (Slack is usually first).
5. Add per-CIK cursor (Hardening §1) so polling cost is sub-linear in event history.
6. Wire `run_once` into k8s CronJob or systemd timer.
7. Put metrics in front of the orchestrator before turning the firehose on.
8. Add the cost-overrun circuit breaker.
9. Then — only then — point it at production entities.

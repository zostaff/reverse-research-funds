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

### Monitors (P0 if you actually want continuous coverage)

| Module | What's missing | Effort | Pointers |
|---|---|---|---|
| `monitors/uspto_monitor.py` | Whole impl | M (2-3 days) | USPTO assignment-search API + PatentsView. See docstring. |
| `monitors/pacer_monitor.py` | Whole impl | L (1-2 weeks, billing complexity) | PACER (paid, per-page) or free CourtListener mirror. **Cost-discipline is critical.** |
| `monitors/regulator_press_monitor.py` | Whole impl | M | RSS feeds for SEC/SEBI/FCA/ESMA/BaFin via `feedparser`. |
| `monitors/github_monitor.py` | Whole impl | M | GitHub REST/GraphQL search by `author-email:@domain`. Needs PAT for rate-limit headroom. |

Each stub already has the canonical API URL and free alternatives in its docstring.

### Alert channels (P0 for any real notification UX)

| Module | What's missing | Effort | Pointers |
|---|---|---|---|
| `alerts/slack_channel.py` | Whole impl | S (1 day) | Webhook URL POST is simplest; `chat.postMessage` for interactivity. |
| `alerts/email_channel.py` | Whole impl | S (1 day) | SES / Sendgrid / Postmark — **do not use SMTP directly**. |
| Webhook channel (generic) | Doesn't exist | S | Generic POST-to-URL channel for arbitrary downstream consumers. |

### Hardening (P1 — works but will break under load)

1. **Per-CIK high-watermark cursor** for `EdgarMonitor`. Right now every poll re-fetches the *entire* historical tail (last `max_per_cik` filings per form) and relies on `Deduplicator` to drop duplicates. Cheap in tests, expensive in steady state. Add a `last_seen_at` column to a new `monitor_cursors` table and filter the Atom feed by `updated > last_seen_at`.

2. **SEC User-Agent**: SEC blocks GitHub-noreply-style emails (live test produced 403). Document a working format in README + assert it in `EdgarMonitor.__init__` more strictly. Recommend: `"<Real Org Name> <ops@yourdomain.tld>"`.

3. **Backoff on 429/503 beyond the per-request limiter.** The limiter throttles in-flight requests, but a sustained 429 should add exponential backoff + jitter at the monitor level. Add to `MonitoringOrchestrator.run_forever`.

4. **SQLite single-writer**: works for prototype, blows up the moment a second process reads while the orchestrator writes. **Migrate to Postgres** before any deployment longer than a demo. The repository abstraction is already there — just swap the URL in `engine_from_url`.

5. **Scheduler**: `run_forever` is a plain `asyncio.sleep(...)` loop. For prod, use one of:
    - **k8s CronJob** wrapping `run_once` (simplest, no daemon to babysit)
    - **systemd timer** + service unit
    - **APScheduler** in-process if you must keep it inside Python
   Each monitor has `poll_interval_seconds` already — the scheduler just respects it.

6. **PDF wrapping hack**: `enrichment._event_as_pdf` synthesizes a tiny PDF around raw event text so `CachedCorpus` can ingest it. Works for small events; fails silently on content > 1500 chars (truncated). Two ways forward:
   - Add a text-mode to `CachedCorpus` (`text_blocks=[...]` next to `pdf_paths=[...]`) — additive change to existing module.
   - Or use the SEC primary-document URL to fetch the *actual* PDF/HTML for enrichment.

7. **Light-enrichment path**: triage can return `suggested_enrichment="light"`, but `enrich_event` treats it identically to `"full"`. Add a fast path that runs only `hostile_review` with `ensemble_size=1` and no `document_map`. Saves ~70% on borderline events.

8. **Wire triangulation + document_map into enrichment**: currently only `hostile_review` is actually invoked. The `EnrichedEvent` model has fields for the other two; populate them when the event has multiple related documents (e.g. a 13D paired with target's recent 8-Ks).

### Observability (P1)

| Item | Why |
|---|---|
| Prometheus / OpenTelemetry metrics on each pipeline stage | Right now we have structlog only. Production needs cycle duration histograms, per-stage success/failure counters, cost-per-cycle gauge. |
| Alerting on **enrichment failures** (Claude API down, JSON parse failed) | Currently logged at WARN; no escalation. |
| Per-CIK / per-entity dashboards | Trivial once metrics exist. |
| Cost-overrun circuit breaker | If `enrichment_cost_usd` for the day crosses a budget, stop triggering enrichment. |

### Schema migrations (P1)

| Item | Why |
|---|---|
| Alembic setup (`alembic init`, env.py wired to `Base`) | `migrations/0001_initial.sql` exists as documentation; needs to become real Alembic ops before the first schema change. |
| Per-source / per-entity index tuning | Current indexes are minimal (source, hash, type). Profile and add as needed for the queries we run. |

### Security / abuse hygiene (P2)

| Item | Why |
|---|---|
| Validate `source_url` against an allowlist of regulator/SEC hosts before persisting | Stops a misbehaving monitor from poisoning the DB with attacker-controlled URLs. |
| Strip secrets from `raw_content` before storing | If a monitor accidentally captures an auth-token-in-URL, it lands in SQLite. Add a redaction pass. |
| Rate-limit alerts per (entity_id, event_type) per hour | Prevent runaway alert storms on an entity that suddenly files 20 amendments. |

### Documentation / DX (P2)

| Item | Why |
|---|---|
| Sample `config.yaml` shipped in repo | `run_monitor.py` docstring describes the schema; an actual file is friendlier. |
| Per-monitor "what to expect" pages | "On a normal week we see ~N filings per CIK; if you see >M, something's wrong." |
| Triage prompt versioning + regression suite | The triage prompt is the single biggest cost lever. Track its hit-rate on labeled events over time. |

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

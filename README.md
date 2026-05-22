# reverse-quant

A small Python library and a set of notebooks demonstrating six techniques for
**reverse-engineering hedge-fund strategies from public regulatory documents** using
the Anthropic API. It accompanies an article on the Jane Street / SEBI case.

> **Article:** _coming soon — link will be added once the article is published._

## What this is

A reproducible reference implementation of:

1. **Hostile review** — attack a hypothesis with verbatim contradictions from the corpus.
   [`techniques.hostile_review`](src/reverse_quant/techniques/hostile_review.py)
2. **Ensemble framing** — argue the same evidence from incompatible framings and look at where
   they converge. [`techniques.ensemble`](src/reverse_quant/techniques/ensemble.py)
3. **Temporal diff** — diff two versions of the same disclosure with a bias toward removals.
   [`techniques.temporal_diff`](src/reverse_quant/techniques/temporal_diff.py)
4. **Triangulation** — for a single claim, check support / contradict / silent across three
   independent sources. [`techniques.triangulation`](src/reverse_quant/techniques/triangulation.py)
5. **Document map** — produce a navigable structural index of a regulatory document.
   [`techniques.document_map`](src/reverse_quant/techniques/document_map.py)
6. **Adversarial interrogation** — role-play the adversary attacking the document's weakest
   factual assertions. [`techniques.adversarial`](src/reverse_quant/techniques/adversarial.py)

Plus:

- A `CachedCorpus` that loads a set of PDFs once into Anthropic's 1h cache and runs many
  queries cheaply.
- A `cost_calculator` that estimates run cost before you pay.
- An EDGAR client and Form ADV / 13F parsers for the data-gathering side.
- A minute-bar replication module for the quant-side sanity check.

## What this is NOT

- **Not financial advice.** Nothing in this repo is a recommendation to trade or not trade
  anything.
- **Not legal advice.** Outputs are interpretive aids. Regulatory determinations require
  domain experts and primary sources.
- **Not for live trading.** The market-data module is a CONCEPT VERIFICATION on minute bars,
  not a production HFT pipeline.
- **Not a way to bypass NDAs or use private information.** Every example uses public
  documents (SEC EDGAR, SEBI orders, published brochures).

## Quickstart

```bash
git clone https://github.com/zostaff/reverse-research-funds.git
cd reverse-research-funds

# uv handles the lock + venv
uv sync --extra dev

# set your API key
cp .env.example .env
# edit .env and set ANTHROPIC_API_KEY

# (optional) download the SEBI order — see data/README.md
# then run the walkthrough
uv run jupyter lab notebooks/01_case_runner.ipynb
```

Without `uv`, a plain `pip install -e ".[dev]"` works.

## The six techniques in one line each

| Technique | Module | What it answers |
|---|---|---|
| Hostile review | [`hostile_review.py`](src/reverse_quant/techniques/hostile_review.py) | "Where does the document contradict my hypothesis?" |
| Ensemble framing | [`ensemble.py`](src/reverse_quant/techniques/ensemble.py) | "What do incompatible interpretations of the same facts agree on?" |
| Temporal diff | [`temporal_diff.py`](src/reverse_quant/techniques/temporal_diff.py) | "What did the fund stop saying between version N and N+1?" |
| Triangulation | [`triangulation.py`](src/reverse_quant/techniques/triangulation.py) | "Is this claim supported, contradicted, or absent in each source?" |
| Document map | [`document_map.py`](src/reverse_quant/techniques/document_map.py) | "What are the entities, instruments, dates, and money?" |
| Adversarial interrogation | [`adversarial.py`](src/reverse_quant/techniques/adversarial.py) | "What would an experienced adversary attack first?" |

## Cost expectations

Real numbers from running [`notebooks/01_case_runner.ipynb`](notebooks/01_case_runner.ipynb)
on the `jane_street_sebi_2025` case (SEBI order PDF, ~105 pages):

| Step | Cost (USD) |
|---|---|
| Document map | ~$0.40 (cache write) |
| Hostile review | ~$0.10 (cache read) |
| Adversarial interrogation | ~$0.15 (cache read) |
| **Full notebook** | **under $5** |

The cost calculator (`reverse_quant.cost_calculator.estimate_corpus_cost`) gives an
estimate before you spend, and `CachedCorpus.cost_report()` shows the breakdown after.

## Limitations

- **PDF token counts are estimates** (~750 tokens/page). For exact numbers call
  `anthropic.client.messages.count_tokens()`.
- **Numerical verification needs manual checking.** LLM outputs are not a replacement for
  reading the document.
- **Quant replication is concept-only.** `analyse_expiry_day` on minute bars is a sanity
  check; production work needs tick data and the full derivatives book.
- **EDGAR coverage is partial for Form ADV.** Brochure annual amendments live on IAPD,
  not EDGAR — see notebook 02 for the workaround.

## Monitoring (continuous-watch layer)

The techniques are one-shot — you point them at a corpus, you get an answer.
The `monitors/`, `pipelines/`, `alerts/`, `storage/` packages turn that into a
continuous loop: poll public sources, triage cheaply, enrich expensively only
when warranted, and emit analyzed alerts with full provenance.

```
EdgarMonitor.poll()        ← reference impl; live SEC, no Anthropic
   ↓
Deduplicator               ← SQLite-backed; never re-analyze the same event
   ↓
triage_event()             ← cheap Haiku call: significant vs noise
   ↓ (only significant)
enrich_event()             ← ensemble hostile_review × N, verify quotes
   ↓
AlertPayload → channels    ← stdout / file (working); slack / email (stubs)
```

**Anti-hallucination contract.** Every claim that reaches an alert has been:

  1. produced by ≥ ⌈N/2⌉+1 of the N ensemble runs (consensus), AND
  2. verified by substring-match against the source document
     (case- and whitespace-insensitive).

Claims that fail either gate are kept in the DB with
`verification_status="failed"` but excluded from the outgoing payload.
[`notebooks/04_monitoring_demo.ipynb`](notebooks/04_monitoring_demo.ipynb)
deliberately injects a fabricated quote to demonstrate the rejection.

**Other monitors (USPTO / PACER / regulator-press / GitHub)** are clean stubs
with `NotImplementedError` and a docstring naming the canonical API + free
alternatives. Implement them by following the pattern of `edgar_monitor.py`.

**Slack / email alert channels** are stubs by design — this commit is
architecture, not deployment. The `AlertChannel` protocol is one method
(`async send`), so wiring up a real provider is local.

**Run it:**

```bash
python scripts/seed_database.py
python scripts/run_monitor.py --config config.yaml --once     # one cycle
python scripts/run_monitor.py --config config.yaml --forever  # daemon
```

**Cost projection:**

```python
from reverse_quant.cost_calculator import estimate_monitoring_cost
estimate_monitoring_cost(events_per_day=200, enrichment_fraction=0.05, ensemble_size=3)
# → daily/monthly USD breakdown for triage + enrichment
```

**Production migration path** (not implemented; documented):
  - SQLite → Postgres (replace one URL in `engine_from_url`)
  - In-process polling → k8s CronJob or APScheduler-on-systemd
  - stdout alerts → Slack / email / webhook channels (impl behind the
    `AlertChannel` protocol)
  - Per-CIK high-watermark cursor (instead of re-fetching the historical tail)

"Real-time" framing throughout is **near-real-time, poll-based, rate-limited
by source APIs** — do not market it otherwise.

## Use without an API key — via MCP

If you don't want to spend Anthropic API credits, this repo ships a
[Model Context Protocol](https://modelcontextprotocol.io/) server that exposes
every technique as a **prompt** inside Claude Desktop. The analysis then runs on
your Claude.ai subscription instead of metered API tokens.

  1. Install the package locally:
     ```bash
     cd reverse-quant
     pip install -e .
     # confirm the entry point landed on PATH
     which reverse-quant-mcp
     ```

  2. Add the server to Claude Desktop's MCP config
     (`~/Library/Application Support/Claude/claude_desktop_config.json` on macOS,
     `%APPDATA%\Claude\claude_desktop_config.json` on Windows):
     ```json
     {
       "mcpServers": {
         "reverse-quant": {
           "command": "/abs/path/to/reverse-quant/.venv/bin/reverse-quant-mcp"
         }
       }
     }
     ```

  3. Restart Claude Desktop. Open a new chat — the prompts now appear under the
     `/` menu:
     - `/hostile_review`  — attack a hypothesis
     - `/document_map`    — extract structural map
     - `/temporal_diff`   — diff two attached versions
     - `/triangulation`   — claim across three sources
     - `/ensemble`        — multi-frame analysis
     - `/adversarial_interrogation`  — adversary's view

     Plus two helper tools:
     - `list_corpus_documents()` — discover PDFs under `data/raw/`
     - `get_technique_instructions(technique)` — inspect a prompt template

  4. Drag a PDF (e.g. the SEBI order) into the chat, invoke a prompt, fill in
     its arguments. Claude reads the PDF and runs the technique using your
     subscription — no API key, no metered cost.

This is the "zero-friction reading mode": you can iterate on hypotheses in a
normal chat instead of editing notebooks. See
[`src/reverse_quant/mcp_server.py`](src/reverse_quant/mcp_server.py) for the
server source.

## Adding a new investigation (case)

The library is fund-agnostic; each investigation lives as a YAML file under
`cases/`. No Python changes needed to add one.

```bash
reverse-quant new-case my_investigation       # scaffold from _template
$EDITOR cases/my_investigation/case.yaml      # fill in documents + hypothesis
reverse-quant doctor my_investigation         # check that PDFs are on disk
```

Then open `notebooks/01_case_runner.ipynb`, change the first cell to
`CASE = "my_investigation"`, and run all. Same notebook, any case.

See [`cases/README.md`](cases/README.md) for the full case schema and conventions.

## Adding your own document corpus (low-level)

```python
from pathlib import Path
from reverse_quant.client import AnthropicClient
from reverse_quant.corpus import CachedCorpus
from reverse_quant.techniques import hostile_review

client = AnthropicClient()
corpus = CachedCorpus(
    pdf_paths=[Path("my_complaint.pdf"), Path("my_response.pdf")],
    client=client,
)

review = hostile_review(corpus, hypothesis="my single-sentence hypothesis here")
print(review.killshot or "no killshot found in corpus")
```

## Contributing

PRs welcome, especially:

- Additional techniques (parametric prompts to find prompt-injection / hallucination modes
  of the existing ones).
- Failure-mode test cases (documents where a technique should NOT find anything but does).
- Vendor-specific market-data loaders for `market_data/`.

Run `ruff check src/ tests/`, `mypy src/`, and `pytest` before opening a PR.

## License

[MIT](LICENSE).

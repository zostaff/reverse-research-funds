# Contributing to reverse-quant

Thanks for the interest. The bar for accepting changes is high in two specific
places — please read those sections carefully before opening a PR.

## Quickstart

```bash
git clone https://github.com/zostaff/reverse-research-funds.git
cd reverse-research-funds
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

ruff check src/ tests/ scripts/
mypy src/                        # we run `--strict`
pytest -q                        # 180 tests, all mocked
```

CI must be green on Python 3.11, 3.12, and 3.13 before review.

## Where contributions are most welcome

In rough priority order:

1. **New monitor implementations** (`src/reverse_quant/monitors/`). PACER is
   still a stub; if you have access and can wire it up safely with the
   per-page cost discipline documented in its docstring, that would help.
2. **Failure-mode test cases.** Documents where a technique should NOT find
   anything but does. These are the most valuable contributions because
   they harden the anti-hallucination contract (see below).
3. **Vendor-specific market-data loaders** for `market_data/` — Truedata,
   Kite Connect, Upstox, etc.
4. **Documentation**: per-monitor "what to expect" volume baselines once
   the system is running long enough to have prod numbers.
5. **Alembic migrations** beyond the initial schema.

## Where the bar is high

### 1. Anti-hallucination contract

Every claim that reaches an alert has been:

  1. produced by ≥ ⌈N/2⌉+1 of the N ensemble runs, AND
  2. verified by substring-match against the source document.

**Do not relax this.** Specifically:

  - Don't widen `verify_quote` to fuzzy / semantic match. If the model can't
    be bothered to quote verbatim, its claim doesn't ship.
  - Don't add a "trust the model" code path that bypasses verification.
  - Don't lower the ensemble threshold below strict majority.

If you have an idea that genuinely improves verification without weakening
it (e.g. better page-reference parsing, multilingual whitespace handling,
LaTeX/Unicode normalization for academic-paper sources), open an issue
first and we'll discuss.

### 2. Triage prompt changes

The triage prompt is the single biggest cost lever — a small wording change
can shift the significant/skip ratio by 2-3x.

Procedure for any change to `_build_triage_prompt` or `_TRIAGE_RULES_BY_TYPE`:

  1. Bump `TRIAGE_PROMPT_VERSION` in `src/reverse_quant/pipelines/triage.py`.
  2. Add to `tests/triage_fixtures.json` if the change is about a new event
     type or a known false-positive / false-negative.
  3. Make sure `tests/test_phase_h.py` still passes for the new version.
  4. Document the change rationale in the PR description.

The persisted version lets us A/B compare and roll back, so prompt edits
are reversible — but only if we keep the discipline.

## Style + structure

- Type hints throughout. We run `mypy --strict`.
- `from __future__ import annotations` at the top of every new module.
- Docstrings on public functions, modules, and Pydantic models — write the
  *why*, not the *what*.
- Keep `src/reverse_quant/techniques/` fund-agnostic. Per-fund logic belongs
  in `cases/<slug>/case.yaml`.
- New monitors follow the protocol in `monitors/base.py`. Reuse
  `_http_retry.get_with_backoff` and `_cursors.filter_by_cursor` instead of
  rolling your own.
- New alert channels follow the protocol in `alerts/base.py` (one `async send`
  method). Read provider credentials from env vars in the constructor — never
  log them.

## Tests

- New code needs tests in `tests/`. The convention is one `test_*.py` per
  module or per phase of work.
- All tests must run with no real API calls and no real network. Use
  `conftest.FakeSDK` for Anthropic, `httpx.MockTransport` for HTTP.
- The mocked SDK is the only place where real Anthropic shapes are
  approximated; if you need a new shape, add it there.

## Commits + PRs

- One coherent change per commit; use the body to explain the *why*.
- Reference issues in the PR description.
- Keep the diff focused — refactors and feature work in separate PRs.
- `docs/PRODUCTION_TODO.md` is the canonical "what's done / what's still
  P2" list. Update it in the same PR if you close a P1/P2 item.

## License

By contributing you agree your work is licensed under [MIT](LICENSE).

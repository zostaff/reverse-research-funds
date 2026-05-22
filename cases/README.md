# cases/

Each subdirectory here is one investigation. A case is **data + hypothesis +
which techniques to run** — no Python code. The library in `src/reverse_quant/`
stays fund-agnostic; new cases are added by dropping a directory.

## Anatomy

```
cases/
├── _template/                 # copy this when you start a new case
│   └── case.yaml
├── jane_street_sebi_2025/     # worked example
│   └── case.yaml
└── <your_slug>/
    ├── case.yaml              # required
    └── notes.md               # optional analyst notes
```

`case.yaml` carries:

| field | what |
|---|---|
| `slug` | directory name; used as a stable identifier |
| `title`, `subject`, `regulator`, `date` | display metadata |
| `documents` | list of `{role, path, url, description}` — paths relative to project root |
| `hypothesis` | the single sentence techniques like `hostile_review` will attack |
| `techniques` | which techniques the case-runner notebook should execute, in order |
| `adversarial_args` | per-technique args (only used when needed) |
| `notes` | free-form text; never sent to the model |

## Start a new case

```bash
# CLI:
reverse-quant new-case my_investigation
# or by hand:
cp -r cases/_template cases/my_investigation
```

Then:

1. Edit `cases/my_investigation/case.yaml`. Fill in `documents` paths and
   `hypothesis`. Leave `techniques` as-is if you want the default trio.
2. Download the documents the YAML references (paths are relative to project
   root; default conventional location is `data/raw/<case-slug>/`).
3. Run the case:
   - **In a notebook:** open `notebooks/case_runner.ipynb`, set the first cell
     to `CASE = "my_investigation"`, run all.
   - **In Claude Desktop (no API key):** invoke `/hostile_review` etc. and pass
     the case's hypothesis; the MCP server exposes `list_cases()` and
     `get_case(slug)` tools so Claude can discover what's available.

## What "primary" / "secondary" / "old_version" mean

The loader treats `role` as a free-form tag. Conventional values:

| role | when |
|---|---|
| `primary` | the document under investigation (regulator's order, complaint, etc.) |
| `secondary` | a supporting public document (fund's response, contemporaneous filings) |
| `old_version`, `new_version` | inputs for `temporal_diff` |
| `source_a`, `source_b`, `source_c` | inputs for `triangulation` |

Techniques themselves don't read `role`; the case-runner notebook does, to wire
up the right inputs.

## Privacy & legal

Only commit `case.yaml`. **Never commit the actual document PDFs** — they may
have redistribution restrictions, and they bloat the repo. `.gitignore` already
excludes `data/raw/`.

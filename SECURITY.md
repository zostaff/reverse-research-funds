# Security policy

## Supported versions

Only the latest released minor version receives security fixes. The project is
on a fast-moving 0.x cadence — pin to a specific release in production, and
plan to track new minor releases.

| Version | Supported |
|---------|-----------|
| 0.1.x   | ✅        |
| < 0.1   | ❌        |

## Reporting a vulnerability

**Do not open a public GitHub issue for security-sensitive reports.**

Use [GitHub Private Vulnerability Reporting](https://github.com/zostaff/reverse-research-funds/security/advisories/new)
on this repo, or open a private security advisory directly via the Security
tab on GitHub.

Please include:

  - A clear description of the vulnerability and its impact.
  - Reproduction steps or a minimal proof-of-concept.
  - Affected version(s) / commit hash(es).
  - Your assessment of severity (Critical / High / Medium / Low) and CVSS
    if you have one.

We will acknowledge receipt within **3 business days** and aim to ship a fix
or mitigation within **30 days** for High/Critical, **90 days** for Medium,
and on a best-effort basis for Low.

## Threat model — what this project does and does not protect against

**In scope:**

  - The monitoring layer never persists live secrets in `events.raw_content`.
    The redaction pass strips `sk-ant-*`, OpenAI keys, GitHub tokens, AWS
    access key IDs, Slack tokens, JWTs, PEM private-key blocks, and
    `Authorization: Bearer` headers before write. New secret shapes can be
    added to `reverse_quant.redaction._PATTERNS`.
  - `EventRepository.save_event` refuses URLs whose host is not on the
    allowlist (`DEFAULT_ALLOWED_HOSTS`). A misbehaving or compromised
    monitor cannot poison the DB with attacker-controlled URLs.
  - The MCP server only reads files under the project root and only calls
    out to Anthropic via the local Claude Desktop client. It does not open
    arbitrary network sockets.
  - Email rendering escapes HTML and refuses non-http(s) URLs in source
    links — fabricated `javascript:` hrefs cannot reach a recipient.

**Out of scope:**

  - The Anthropic API key, if you use one, is your responsibility. The
    project reads it from `ANTHROPIC_API_KEY` and from `.env`; both are
    gitignored.
  - Prompt-injection attacks via crafted document content are a known open
    area. The verbatim-quote verification gate provides defense-in-depth
    (a successful prompt injection still cannot make us emit fabricated
    quotes), but it does not protect against an attacker who can persuade
    the model to mis-summarize legitimately-quoted content.
  - Compromise of the Anthropic / GitHub / Slack / Sendgrid / Postmark
    accounts that the project authenticates to. Rotate those credentials
    independently.
  - Side-channel inference (e.g. timing or cost-volume analysis) of which
    documents are being polled.

## Hardening checklist for production

If you are deploying the monitoring layer in production, please also:

  1. Run with a **dedicated** Anthropic API key, not a shared org key.
  2. Set `Config.daily_cost_cap_usd` to a real number — the breaker only
     works if the cap is set.
  3. Migrate `EventRepository` to Postgres (`postgresql+psycopg://...`); the
     code path is ready. SQLite single-writer will block under concurrent
     access.
  4. Restrict the FastAPI ops surface (`--serve`) to a private network — it
     exposes `raw_content` (already redacted, but still sensitive).
  5. Audit `tracked_entities/seed_entities.yaml` and any custom registry
     entries for accidentally-tracked private email domains.

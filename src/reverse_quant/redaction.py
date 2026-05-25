"""Secret-redaction pass applied to `raw_content` before persistence.

A misbehaving monitor — or a regulator press release that mistakenly quoted
an internal log line — can land a live token in our `events.raw_content`
column. We never want that on disk.

The redactor runs in `EventRepository.save_event` BEFORE the row is written.
Original (unredacted) content is discarded; downstream stages see only the
redacted form. If you need the unredacted text for debugging, re-fetch from
source — `source_url` is preserved.

Pattern set is conservative — we only match high-confidence shapes (specific
prefixes / formats). False positives are cheaper than false negatives here.
"""

from __future__ import annotations

import re

REDACTED = "[REDACTED]"

_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    # Anthropic API keys
    ("anthropic_api_key", re.compile(r"sk-ant-api\d{2}-[A-Za-z0-9_-]{20,}")),
    # OpenAI API keys (and project-scoped variants)
    ("openai_api_key", re.compile(r"sk-(?:proj-)?[A-Za-z0-9_-]{20,}")),
    # GitHub tokens: ghp_, gho_, ghu_, ghs_, ghr_
    ("github_token", re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}")),
    # AWS access key IDs (AKIA / ASIA)
    ("aws_access_key_id", re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")),
    # AWS secret access keys — base64-ish, 40 chars, but ambiguous without
    # context; only match when prefixed by an obvious key-name.
    ("aws_secret_access_key", re.compile(
        r"(?i)(?:aws_secret_access_key|aws_secret|secret_access_key)\s*[:=]\s*[\"']?([A-Za-z0-9/+=]{40})[\"']?"
    )),
    # Slack tokens (xoxa, xoxb, xoxp, xoxr, xoxs)
    ("slack_token", re.compile(r"xox[abprs]-[A-Za-z0-9-]{10,}")),
    # JWTs (header.payload.signature, three base64url segments)
    ("jwt", re.compile(r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}")),
    # Generic "Authorization: Bearer <token>" headers leaked in logs
    ("bearer_token", re.compile(r"(?i)(authorization\s*:\s*bearer\s+)[A-Za-z0-9._-]{16,}")),
    # PEM private-key blocks
    ("private_key_block", re.compile(
        r"-----BEGIN (?:RSA |EC |DSA |OPENSSH )?PRIVATE KEY-----[\s\S]+?-----END (?:RSA |EC |DSA |OPENSSH )?PRIVATE KEY-----"
    )),
)


def redact(text: str) -> tuple[str, list[str]]:
    """Return (redacted_text, list_of_pattern_names_that_matched)."""
    if not text:
        return text, []
    matched: list[str] = []
    for name, pattern in _PATTERNS:
        # Special case: AWS secret pattern uses a capture group for the value.
        if name == "aws_secret_access_key":
            new_text, n = pattern.subn(
                lambda m: m.group(0).replace(m.group(1), REDACTED), text
            )
        elif name == "bearer_token":
            new_text, n = pattern.subn(rf"\1{REDACTED}", text)
        else:
            new_text, n = pattern.subn(REDACTED, text)
        if n > 0:
            matched.append(name)
            text = new_text
    return text, matched

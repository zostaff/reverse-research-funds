"""Stub: GitHub commit / org activity monitor for tracked email domains.

Funds rarely commit code under their corporate email, but their employees often
do open-source work tagged with `@fund.com` git config. Surfacing those commits
flags hiring shifts, library bets, and the occasional leak of internal tech.

Implementation pattern:

  - GitHub REST commit search:
      https://docs.github.com/en/rest/search/search#search-commits
    Query: `author-email:@<domain>` — requires the `Accept: cloche-preview` header.
  - GitHub GraphQL search v4:
      https://docs.github.com/en/graphql/reference/queries#search
    Better for "all commits across all repos by email domain" than REST.
  - Per-org activity feeds:
      https://api.github.com/orgs/<org>/events  (public events only)

Requires a GitHub PAT for rate-limit headroom (60 → 5000 req/hr).
Be mindful of `tracked_entities.email_domains[]` — only personal-email-domain
filtering, never private repo content.
"""

from __future__ import annotations

from reverse_quant.monitors.base import MonitorEvent


class GithubMonitor:
    source_name: str = "github"
    poll_interval_seconds: int = 3600

    def __init__(self, tracked_email_domains: list[str], github_pat: str | None = None) -> None:
        self.tracked_email_domains = tracked_email_domains
        self.github_pat = github_pat

    async def poll(self) -> list[MonitorEvent]:
        raise NotImplementedError(
            "GithubMonitor is a stub. See module docstring for the search endpoints."
        )

    async def fetch_full_content(self, event_id: str) -> str:
        raise NotImplementedError("GithubMonitor is a stub.")

"""Package-name and repository-URL normalisation shared by every component."""

from __future__ import annotations

import re

_PEP503 = re.compile(r"[-_.]+")
_GH = re.compile(
    r"^(?:git\+)?(?:https?://|git://|ssh://git@|git@)?(?:www\.)?github\.com[/:]"
    r"(?P<owner>[A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))/(?P<repo>[A-Za-z0-9._-]+?)"
    r"(?:\.git)?(?:[/#?@].*)?$",
    re.IGNORECASE,
)
# GitHub paths that are not repositories.
_NOT_OWNERS = {"sponsors", "orgs", "users", "settings", "marketplace", "features", "about"}


def normalize(name: str) -> str:
    """PEP 503: lowercase, and runs of '-', '_' and '.' become a single '-'."""
    return _PEP503.sub("-", name).lower().strip()


def github_repo(url: str | None) -> str | None:
    """Return 'owner/repo' (lowercase) for a GitHub URL, or None."""
    if not url:
        return None
    m = _GH.match(url.strip())
    if not m:
        return None
    owner, repo = m.group("owner").lower(), m.group("repo").lower()
    if owner in _NOT_OWNERS or repo in {"", ".", ".."}:
        return None
    return f"{owner}/{repo}"

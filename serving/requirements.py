"""Parse a pasted requirements.txt into package names, with clear messages for what is skipped.

Handles pins, ranges, extras, environment markers, comments, line continuations and --hash
options. Includes (-r/-c) cannot be followed from a paste, so they are reported. URLs, VCS
links, direct references (`name @ url`) and local paths are rejected with a message, because
they do not name a PyPI release to score.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from packaging.requirements import InvalidRequirement, Requirement
from packaging.specifiers import SpecifierSet

from common.names import normalize

MAX_LINES = 2000
MAX_REQUIREMENTS = 300

_COMMENT = re.compile(r"(^|\s)#.*$")
_URL = re.compile(r"^[a-z][a-z0-9+.-]*://", re.IGNORECASE)
_VCS = re.compile(r"^(git|hg|svn|bzr)\+", re.IGNORECASE)
_ARCHIVE = re.compile(r"\.(whl|tar\.gz|tgz|zip|tar\.bz2)$", re.IGNORECASE)
_PER_REQ_OPTION = re.compile(r"\s--(hash|config-settings|global-option|install-option)[= ]\S+")
_INCLUDE = {"-r", "--requirement", "-c", "--constraint"}
_EDITABLE = {"-e", "--editable"}
_IGNORED_OPTIONS = {
    "-i",
    "--index-url",
    "--extra-index-url",
    "--no-index",
    "-f",
    "--find-links",
    "--trusted-host",
    "--pre",
    "--no-binary",
    "--only-binary",
    "--prefer-binary",
    "--require-hashes",
    "--use-feature",
    "--upgrade-strategy",
}


@dataclass
class ParsedRequirement:
    name: str
    raw_name: str
    specifier: str
    pinned_version: str | None
    extras: list[str]
    marker: str | None
    line: int


@dataclass
class ParseResult:
    requirements: list[ParsedRequirement] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    rejected: list[str] = field(default_factory=list)

    @property
    def names(self) -> list[str]:
        return [r.name for r in self.requirements]


def _logical_lines(text: str) -> list[tuple[int, str]]:
    """Join backslash continuations; return (first line number, content) pairs."""
    out: list[tuple[int, str]] = []
    buf, start = "", 0
    for i, raw in enumerate(text.splitlines()[:MAX_LINES], start=1):
        line = raw.rstrip()
        if not buf:
            start = i
        if line.endswith("\\"):
            buf += line[:-1] + " "
            continue
        buf += line
        out.append((start, buf))
        buf = ""
    if buf:
        out.append((start, buf))
    return out


def _pinned(spec: SpecifierSet) -> str | None:
    specs = list(spec)
    if len(specs) == 1 and specs[0].operator in ("==", "===") and "*" not in specs[0].version:
        return specs[0].version
    return None


def _looks_like_path(s: str) -> bool:
    if "://" in s:  # `name @ https://...` is a direct reference, handled after parsing
        return False
    return (
        s.startswith((".", "/", "~", "file:"))
        or "\\" in s
        or bool(_ARCHIVE.search(s))
        or (len(s) > 1 and s[1] == ":")
    )


def parse_requirements(text: str) -> ParseResult:
    res = ParseResult()
    seen: dict[str, ParsedRequirement] = {}
    for lineno, raw in _logical_lines(text):
        line = _COMMENT.sub("", raw).strip()
        if not line:
            continue
        head = line.split(None, 1)[0]
        opt = head.split("=", 1)[0]
        if opt in _INCLUDE:
            target = line.split(None, 1)[1] if " " in line else head.split("=", 1)[-1]
            res.warnings.append(
                f"line {lineno}: skipped include '{target}': paste its contents "
                "too if you want it scored"
            )
            continue
        if opt in _EDITABLE:
            res.rejected.append(
                f"line {lineno}: editable install '{line}' points at local code "
                "or a repository, not a PyPI release"
            )
            continue
        if opt in _IGNORED_OPTIONS:
            res.warnings.append(f"line {lineno}: ignored pip option '{opt}'")
            continue
        if line.startswith("-"):
            res.warnings.append(f"line {lineno}: ignored unknown option '{head}'")
            continue
        line = _PER_REQ_OPTION.sub("", " " + line).strip()
        if _URL.match(line) or _VCS.match(line):
            res.rejected.append(
                f"line {lineno}: '{line}' is a URL; only PyPI package names can be scored"
            )
            continue
        if _looks_like_path(line.split(";")[0].strip()):
            res.rejected.append(
                f"line {lineno}: '{line}' is a local path; only PyPI package names can be scored"
            )
            continue
        try:
            req = Requirement(line)
        except InvalidRequirement as exc:
            res.rejected.append(f"line {lineno}: could not parse '{line}' ({exc})")
            continue
        if req.url:
            res.rejected.append(
                f"line {lineno}: '{req.name}' is installed from a URL "
                f"({req.url}); only PyPI releases can be scored"
            )
            continue
        name = normalize(req.name)
        if name in seen:
            continue  # same package under another environment marker
        parsed = ParsedRequirement(
            name=name,
            raw_name=req.name,
            specifier=str(req.specifier),
            pinned_version=_pinned(req.specifier),
            extras=sorted(req.extras),
            marker=str(req.marker) if req.marker else None,
            line=lineno,
        )
        seen[name] = parsed
        res.requirements.append(parsed)
        if len(res.requirements) >= MAX_REQUIREMENTS:
            res.warnings.append(f"stopped after {MAX_REQUIREMENTS} requirements")
            break
    return res

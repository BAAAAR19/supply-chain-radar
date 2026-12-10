"""Features for the v2 malicious-release scorer.

SAFETY: package archives are opened only as data with zipfile/tarfile, and Python source is
parsed with `ast`. Nothing is installed, imported, compiled to bytecode or executed.
"""

from __future__ import annotations

import ast
import io
import math
import re
import tarfile
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from common.names import normalize

MAX_ARCHIVE_BYTES = 25 * 1024 * 1024
MAX_MEMBER_BYTES = 2 * 1024 * 1024
MAX_FILES = 400

# --- name features --------------------------------------------------------------------------

_KEYBOARD = ["1234567890-", "qwertyuiop", "asdfghjkl", "zxcvbnm"]
_POS = {c: (r, i) for r, row in enumerate(_KEYBOARD) for i, c in enumerate(row)}
FREE_MAIL = {
    "gmail.com",
    "outlook.com",
    "hotmail.com",
    "yahoo.com",
    "proton.me",
    "protonmail.com",
    "mail.ru",
    "qq.com",
    "163.com",
    "icloud.com",
    "yandex.ru",
    "gmx.com",
}
DISPOSABLE_HINTS = (
    "tempmail",
    "mailinator",
    "guerrillamail",
    "10minutemail",
    "sharklasers",
    "yopmail",
    "trashmail",
)


def levenshtein(a: str, b: str, limit: int = 3) -> int:
    """Edit distance where swapping two adjacent letters counts as one edit (optimal string
    alignment), since transpositions are the most common typosquat. Stops early past `limit`."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    pprev: list[int] = []
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb))
            if i > 1 and j > 1 and ca == b[j - 2] and a[i - 2] == cb:
                cur[j] = min(cur[j], pprev[j - 2] + 1)
        if min(cur) > limit and (i == len(a) or min(prev) > limit):
            return limit + 1
        pprev, prev = prev, cur
    return prev[-1]


def keyboard_distance(a: str, b: str) -> float:
    """Mean physical key distance over substituted characters (same length only)."""
    if len(a) != len(b):
        return math.inf
    diffs = [(x, y) for x, y in zip(a, b, strict=True) if x != y]
    if not diffs or any(x not in _POS or y not in _POS for x, y in diffs):
        return math.inf
    return sum(math.dist(_POS[x], _POS[y]) for x, y in diffs) / len(diffs)


def typo_patterns(name: str, target: str) -> list[str]:
    out: list[str] = []
    if name == target:
        return out
    if name.replace("-", "") == target.replace("-", ""):
        out.append("separator change")
    if name == target + "s" or name + "s" == target:
        out.append("added or dropped 's'")
    if len(name) == len(target):
        d = [i for i in range(len(name)) if name[i] != target[i]]
        if (
            len(d) == 2
            and d[1] == d[0] + 1
            and name[d[0]] == target[d[1]]
            and name[d[1]] == target[d[0]]
        ):
            out.append("swapped letters")
    if len(name) == len(target) + 1 and any(
        name[:i] + name[i + 1 :] == target for i in range(len(name))
    ):
        out.append("extra letter")
    if len(name) + 1 == len(target) and any(
        target[:i] + target[i + 1 :] == name for i in range(len(target))
    ):
        out.append("missing letter")
    for affix in ("python-", "py-", "-python", "-py", "-dev", "-lib", "-utils", "-sdk"):
        if name in (affix + target, target + affix) or name == target.replace(affix, ""):
            out.append(f"affix '{affix.strip('-')}'")
    return out


@dataclass
class NameIndex:
    """Popular package names, bucketed by length for fast near-neighbour lookups."""

    popular: list[str]
    import_names: dict[str, str] = field(default_factory=dict)  # import name -> package

    def __post_init__(self) -> None:
        self.set = set(self.popular)
        self.by_len: dict[int, list[str]] = {}
        for n in self.popular:
            self.by_len.setdefault(len(n), []).append(n)

    def features(self, raw_name: str) -> dict[str, Any]:
        name = normalize(raw_name)
        best, best_d = None, 99
        for ln in range(len(name) - 2, len(name) + 3):
            for cand in self.by_len.get(ln, []):
                if cand == name:
                    continue
                d = levenshtein(name, cand, limit=2)
                if d < best_d:
                    best, best_d = cand, d
        is_popular = name in self.set
        patterns = typo_patterns(name, best) if best and best_d <= 2 else []
        collides = self.import_names.get(name.replace("-", "_"))
        return {
            "name_is_popular": is_popular,
            "name_min_edit_distance": best_d if best else 99,
            "name_nearest_popular": best if best_d <= 2 else None,
            "name_keyboard_distance": keyboard_distance(name, best) if best else math.inf,
            "name_typo_patterns": patterns,
            "name_import_collision": bool(collides) and collides != name and not is_popular,
            "name_length": len(name),
            "name_digits": sum(c.isdigit() for c in name),
        }


# --- release metadata -----------------------------------------------------------------------


def _major(v: str) -> int | None:
    m = re.match(r"^[vV]?(\d+)", v or "")
    return int(m.group(1)) if m else None


def metadata_features(pypi_json: dict[str, Any], version: str) -> dict[str, Any]:
    info = pypi_json.get("info", {}) or {}
    releases = pypi_json.get("releases", {}) or {}
    others = sorted((v for v in releases if v != version), key=lambda v: (_major(v) or 0, v))
    prev_major = _major(others[-1]) if others else None
    this_major = _major(version)
    email = (info.get("author_email") or info.get("maintainer_email") or "").lower()
    domain = email.rsplit("@", 1)[-1].strip("> ") if "@" in email else ""
    desc = (info.get("description") or "").strip()
    return {
        "is_first_release": len(releases) <= 1,
        "n_previous_releases": max(len(releases) - 1, 0),
        "major_version_jump": (this_major - prev_major)
        if (this_major is not None and prev_major is not None)
        else 0,
        "description_length": len(desc),
        "empty_description": len(desc) < 20,
        "email_free_mail": domain in FREE_MAIL,
        "email_disposable": any(h in domain for h in DISPOSABLE_HINTS),
        "email_missing": not domain,
        "missing_project_urls": not (info.get("project_urls") or info.get("home_page")),
        "no_license": not (info.get("license") or info.get("license_expression")),
    }


# --- static code features -------------------------------------------------------------------

_IP = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_WEBHOOK = re.compile(
    r"(discord(app)?\.com/api/webhooks|hooks\.slack\.com|api\.telegram\.org/bot"
    r"|pastebin\.com|transfer\.sh|ngrok\.io|requestbin|webhook\.site)",
    re.IGNORECASE,
)
_SENSITIVE_PATHS = re.compile(
    r"(\.ssh|id_rsa|\.aws/credentials|\.npmrc|\.pypirc|\.git-credentials|Login Data|"
    r"Local State|cookies\.sqlite|Chrome/User Data|Mozilla/Firefox|\.config/gcloud|"
    r"keychain|wallet\.dat|Exodus|discord/Local Storage)",
    re.IGNORECASE,
)
_NET_MODULES = {
    "socket",
    "urllib",
    "urllib2",
    "urllib3",
    "requests",
    "http",
    "httpx",
    "aiohttp",
    "ftplib",
    "smtplib",
    "telnetlib",
    "paramiko",
}
_EXEC_CALLS = {"exec", "eval", "compile", "__import__"}
_PROC_CALLS = {
    "system",
    "popen",
    "Popen",
    "call",
    "check_call",
    "check_output",
    "run",
    "spawn",
    "startfile",
    "execv",
    "execve",
}
_INSTALL_HOOKS = {"install", "develop", "egg_info", "build_py", "bdist_wheel", "sdist", "build_ext"}


def shannon_entropy(s: str) -> float:
    if not s:
        return 0.0
    counts = Counter(s)
    n = len(s)
    return -sum(c / n * math.log2(c / n) for c in counts.values())


@dataclass
class CodeStats:
    files: int = 0
    py_files: int = 0
    parse_errors: int = 0
    setup_py: bool = False
    install_hook_override: bool = False
    exec_calls: int = 0
    process_calls: int = 0
    network_imports: int = 0
    base64_calls: int = 0
    env_reads: int = 0
    long_strings: int = 0
    high_entropy_strings: int = 0
    max_line_length: int = 0
    hardcoded_ips: int = 0
    webhook_urls: int = 0
    sensitive_paths: int = 0
    install_time_suspicious: int = 0  # suspicious calls inside setup.py / top-level __init__.py
    truncated: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {f"code_{k}": v for k, v in self.__dict__.items()}


class _Visitor(ast.NodeVisitor):
    def __init__(self, stats: CodeStats, install_time: bool) -> None:
        self.s, self.install_time = stats, install_time

    def _flag(self) -> None:
        if self.install_time:
            self.s.install_time_suspicious += 1

    def visit_Import(self, node: ast.Import) -> None:
        for a in node.names:
            if a.name.split(".")[0] in _NET_MODULES:
                self.s.network_imports += 1
                self._flag()

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if (node.module or "").split(".")[0] in _NET_MODULES:
            self.s.network_imports += 1
            self._flag()

    def visit_Call(self, node: ast.Call) -> None:
        fn = node.func
        name = (
            fn.id if isinstance(fn, ast.Name) else fn.attr if isinstance(fn, ast.Attribute) else ""
        )
        if name in _EXEC_CALLS:
            self.s.exec_calls += 1
            self._flag()
        elif name in _PROC_CALLS:
            owner = (
                fn.value.id
                if isinstance(fn, ast.Attribute) and isinstance(fn.value, ast.Name)
                else ""
            )
            if owner in {"os", "subprocess", ""} or name in {"Popen", "system", "popen"}:
                self.s.process_calls += 1
                self._flag()
        elif name in {"b64decode", "b32decode", "a85decode", "unhexlify", "fromhex", "decompress"}:
            self.s.base64_calls += 1
            self._flag()
        elif name in {"getenv"} or (
            isinstance(fn, ast.Attribute)
            and name == "get"
            and isinstance(fn.value, ast.Attribute)
            and fn.value.attr == "environ"
        ):
            self.s.env_reads += 1
        self.generic_visit(node)

    def visit_Subscript(self, node: ast.Subscript) -> None:
        if isinstance(node.value, ast.Attribute) and node.value.attr == "environ":
            self.s.env_reads += 1
        self.generic_visit(node)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        for b in node.bases:
            bname = (
                b.id if isinstance(b, ast.Name) else b.attr if isinstance(b, ast.Attribute) else ""
            )
            if bname in _INSTALL_HOOKS:
                self.s.install_hook_override = True
        self.generic_visit(node)

    def visit_keyword(self, node: ast.keyword) -> None:
        if node.arg == "cmdclass":
            self.s.install_hook_override = True
        self.generic_visit(node)

    def visit_Constant(self, node: ast.Constant) -> None:
        if isinstance(node.value, str):
            v = node.value
            if len(v) > 200:
                self.s.long_strings += 1
                if shannon_entropy(v) > 5.0:
                    self.s.high_entropy_strings += 1
                    self._flag()
            self.s.hardcoded_ips += len(
                [ip for ip in _IP.findall(v) if not ip.startswith(("127.", "0.", "255."))]
            )
            if _WEBHOOK.search(v):
                self.s.webhook_urls += 1
                self._flag()
            if _SENSITIVE_PATHS.search(v):
                self.s.sensitive_paths += 1
                self._flag()


def _members(data: bytes, filename: str) -> list[tuple[str, bytes]]:
    """Read text-like members from a wheel/zip or sdist tarball, as bytes, never extracting
    to disk and never following links."""
    out: list[tuple[str, bytes]] = []
    if filename.endswith((".whl", ".zip", ".egg")):
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            for info in zf.infolist()[:MAX_FILES]:
                if info.is_dir() or info.file_size > MAX_MEMBER_BYTES:
                    continue
                out.append((info.filename, zf.read(info)))
    elif filename.endswith((".tar.gz", ".tgz", ".tar.bz2", ".tar")):
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as tf:
            for m in tf.getmembers()[:MAX_FILES]:
                if not m.isfile() or m.size > MAX_MEMBER_BYTES:
                    continue
                fh = tf.extractfile(m)
                if fh is not None:
                    out.append((m.name, fh.read()))
    return out


def code_features(data: bytes, filename: str) -> dict[str, Any]:
    stats = CodeStats()
    if len(data) > MAX_ARCHIVE_BYTES:
        stats.truncated = True
        return stats.as_dict()
    try:
        members = _members(data, filename)
    except (zipfile.BadZipFile, tarfile.TarError, EOFError, OSError):
        stats.parse_errors += 1
        return stats.as_dict()
    stats.files = len(members)
    for name, raw in members:
        if not name.endswith(".py"):
            continue
        stats.py_files += 1
        text = raw.decode("utf-8", errors="replace")
        stats.max_line_length = max(
            stats.max_line_length, max((len(line) for line in text.splitlines()), default=0)
        )
        base = name.split("/")
        install_time = base[-1] == "setup.py" or (base[-1] == "__init__.py" and len(base) <= 3)
        if base[-1] == "setup.py":
            stats.setup_py = True
        try:
            tree = ast.parse(text, filename=name)  # parse only: no compile, no exec
        except (SyntaxError, ValueError, RecursionError):
            stats.parse_errors += 1
            continue
        _Visitor(stats, install_time).visit(tree)
    return stats.as_dict()


def heuristic_code_score(f: dict[str, Any]) -> tuple[float, list[str]]:
    """Transparent rule score in [0, 1] used until a trained code model exists."""
    rules = [
        (
            f.get("code_install_time_suspicious", 0) > 0,
            0.35,
            "suspicious calls run at install time",
        ),
        (
            f.get("code_install_hook_override", False) and f.get("code_process_calls", 0) > 0,
            0.2,
            "custom install command that starts processes",
        ),
        (f.get("code_webhook_urls", 0) > 0, 0.25, "hard-coded webhook / paste URL"),
        (f.get("code_sensitive_paths", 0) > 0, 0.25, "reads credential or browser data paths"),
        (
            f.get("code_exec_calls", 0) > 0 and f.get("code_base64_calls", 0) > 0,
            0.25,
            "decodes and executes a blob",
        ),
        (f.get("code_high_entropy_strings", 0) > 0, 0.1, "high-entropy string literals"),
        (f.get("code_max_line_length", 0) > 2000, 0.1, "very long lines (obfuscation)"),
        (f.get("code_hardcoded_ips", 0) > 0, 0.1, "hard-coded IP addresses"),
    ]
    score, reasons = 0.0, []
    for hit, w, why in rules:
        if hit:
            score += w
            reasons.append(why)
    return min(score, 1.0), reasons

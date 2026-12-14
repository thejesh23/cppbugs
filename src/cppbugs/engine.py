"""Runs the checks over files and turns their reports into findings."""

from __future__ import annotations

import fnmatch
import hashlib
import os
import re
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass
from typing import Iterable, List, Optional, Sequence

import cpplint as _engine

from . import checks
from .rules import RULES, rule_for_engine

SOURCE_EXTENSIONS = {"c", "cc", "cpp", "cxx", "c++", "cu", "h", "hh", "hpp",
                     "hxx", "h++", "cuh", "inl", "ipp", "tpp"}
DEFAULT_EXCLUDES = [".git", "build", "out", "node_modules", "third_party",
                    "vendor", "external", "_deps", "cmake-build-*"]


@dataclass
class Finding:
    path: str
    line: int
    rule: str
    severity: str
    message: str
    code: str

    @property
    def fingerprint(self) -> str:
        """Stable id that survives the line moving up or down."""
        key = f"{self.path}\0{self.rule}\0{' '.join(self.code.split())}"
        return hashlib.sha1(key.encode()).hexdigest()[:16]

    def to_dict(self) -> dict:
        d = asdict(self)
        d["fingerprint"] = self.fingerprint
        return d


def _register_categories() -> None:
    """Lets NOLINT(cppbugs/<rule>) comments name our rules."""
    for rule_id in RULES:
        cat = "cppbugs/" + rule_id
        if cat not in _engine._ERROR_CATEGORIES:
            _engine._ERROR_CATEGORIES.append(cat)


_register_categories()


# Engine messages that name something specific (the call to write, the header
# to include); the rest are replaced with the rule's title.
_KEEP_ENGINE_MESSAGE = {"format-string", "memset-swapped-args",
                        "thread-unsafe-fn", "missing-include"}


def _engine_false_alarm(rule_id: str, message: str, code: str) -> bool:
    """Known safe shapes the engine still reports."""
    if rule_id == "format-string":
        # printf(COLOR_RED) passes a string-literal macro, not user data.
        m = re.search(r'"%s", ([^)]*)\)', message)
        return bool(m and re.fullmatch(r"[A-Z][A-Z0-9_]*",
                                       m.group(1).strip()))
    if rule_id in ("unbounded-sprintf", "unbounded-strcpy"):
        # The function's own declaration, or copying a short literal.
        return bool(re.search(r"\b(?:auto|int|inline|char)\s+\*?\s*"
                              r"(?:sprintf|strcpy|strcat)\s*\(", code)
                    or re.search(r"\bstr(?:cpy|cat)\s*\([^,]+,\s*\"", code))
    return False


def _constant_literal(text: str, message: str) -> bool:
    """printf(msg) is safe when msg is a const pointer to a literal."""
    m = re.search(r'"%s", ([A-Za-z_]\w*)\)', message)
    return bool(m and re.search(
        r"\bconst\s+char\s*\*\s*const\s+" + m.group(1) + r"\s*=\s*\"",
        text))


def analyze_text(path: str, text: str) -> List[Finding]:
    """Returns the findings for one file's contents."""
    lines = [ln.rstrip("\r") for ln in text.split("\n")]
    ext = path.rsplit(".", 1)[-1].lower() if "." in path else "cc"
    found: dict = {}

    def _line(linenum: int) -> str:
        return lines[linenum - 1].strip() if 0 < linenum <= len(lines) else ""

    def on_report(filename, linenum, category, confidence, message):
        if category.startswith("cppbugs/"):
            rule_id = category.split("/", 1)[1]
        else:
            rule_id = rule_for_engine(category, message)
            if rule_id is None or _engine_false_alarm(
                    rule_id, message, _line(linenum)):
                return
            if rule_id == "format-string" and _constant_literal(
                    text, message):
                return
        if (_engine.IsErrorSuppressedByNolint(category, linenum)
                or _engine.IsErrorSuppressedByNolint("cppbugs/" + rule_id,
                                                     linenum)):
            return
        code = _line(linenum)
        if not category.startswith("cppbugs/") and \
                rule_id not in _KEEP_ENGINE_MESSAGE:
            message = RULES[rule_id].title + "."
        severity = RULES[rule_id].severity
        if rule_id == "unbounded-sprintf" and not re.search(r"%-?\d*s", code):
            severity = "low"  # only numbers: bounded unless the buffer is tiny
        key = (linenum, rule_id)
        if key not in found:
            found[key] = Finding(path, linenum, rule_id, severity, message,
                                 code)

    _engine.ProcessFileData(path, ext, lines, on_report, checks.ALL_CHECKS)
    return sorted(found.values(), key=lambda f: (f.line, f.rule))


def analyze_file(path: str) -> List[Finding]:
    with open(path, encoding="utf-8", errors="replace") as fh:
        return analyze_text(path, fh.read())


def _excluded(rel: str, patterns: Sequence[str]) -> bool:
    parts = rel.replace(os.sep, "/").split("/")
    for pat in patterns:
        if fnmatch.fnmatch(rel, pat) or any(fnmatch.fnmatch(p, pat)
                                            for p in parts):
            return True
    return False


def _slash(path: str) -> str:
    """Reports use forward slashes on every OS, like git and SARIF."""
    return path.replace(os.sep, "/")


def discover(paths: Iterable[str],
             excludes: Sequence[str] = DEFAULT_EXCLUDES) -> List[str]:
    """Expands directories into the C/C++ files under them."""
    out: List[str] = []
    for root in paths:
        if os.path.isfile(root):
            out.append(_slash(os.path.normpath(root)))
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            rel_dir = os.path.relpath(dirpath, root)
            dirnames[:] = sorted(
                d for d in dirnames
                if not _excluded(os.path.normpath(os.path.join(rel_dir, d)),
                                 excludes))
            for name in sorted(filenames):
                ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
                rel = os.path.normpath(os.path.join(rel_dir, name))
                if ext in SOURCE_EXTENSIONS and not _excluded(rel, excludes):
                    out.append(_slash(os.path.normpath(
                        os.path.join(dirpath, name))))
    return out


def analyze_paths(files: Sequence[str],
                  jobs: Optional[int] = None) -> List[Finding]:
    """Analyzes files, in parallel when there are many."""
    if jobs is None:
        jobs = os.cpu_count() or 1
    if jobs <= 1 or len(files) < 8:
        results = [analyze_file(f) for f in files]
    else:
        with ProcessPoolExecutor(max_workers=jobs) as pool:
            results = list(pool.map(analyze_file, files, chunksize=8))
    return [f for group in results for f in group]

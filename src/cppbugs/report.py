"""Output formats: text for people, JSON for scripts, SARIF for GitHub."""

from __future__ import annotations

import json
import sys
from collections import Counter
from typing import List, TextIO

from . import __version__
from .engine import Finding
from .rules import RULES, SEVERITIES

_COLORS = {"high": "\033[31m", "medium": "\033[33m", "low": "\033[36m"}
_BOLD, _DIM, _RESET = "\033[1m", "\033[2m", "\033[0m"


def text(findings: List[Finding], out: TextIO, color: bool,
         explain: bool) -> None:
    def c(code: str, s: str) -> str:
        return f"{code}{s}{_RESET}" if color else s

    for f in findings:
        rule = RULES[f.rule]
        out.write(f"{c(_BOLD, f'{f.path}:{f.line}')}: "
                  f"{c(_COLORS[f.severity], f.severity)} "
                  f"[{f.rule}] {f.message}\n")
        if f.code:
            out.write(f"    {c(_DIM, f.code)}\n")
        if explain:
            out.write(f"    why: {rule.why}\n    fix: {rule.fix}\n")
    counts = Counter(f.severity for f in findings)
    if findings:
        parts = [f"{counts[s]} {s}" for s in reversed(SEVERITIES)
                 if counts[s]]
        out.write(f"\n{len(findings)} possible bug"
                  f"{'s' if len(findings) != 1 else ''} ({', '.join(parts)})"
                  "\n")
        if not explain:
            out.write("Run with --explain for why each one is a bug and "
                      "how to fix it.\n")
    else:
        out.write("No bugs found.\n")


def to_json(findings: List[Finding], out: TextIO) -> None:
    json.dump([f.to_dict() for f in findings], out, indent=2)
    out.write("\n")


_SARIF_LEVEL = {"high": "error", "medium": "warning", "low": "note"}


def sarif(findings: List[Finding], out: TextIO) -> None:
    used = sorted({f.rule for f in findings})
    rules = [{
        "id": rid,
        "name": rid,
        "shortDescription": {"text": RULES[rid].title},
        "fullDescription": {"text": RULES[rid].why},
        "help": {"text": RULES[rid].fix},
        "defaultConfiguration": {"level": _SARIF_LEVEL[RULES[rid].severity]},
        "properties": {"tags": ["correctness"]},
    } for rid in used]
    index = {rid: i for i, rid in enumerate(used)}
    results = [{
        "ruleId": f.rule,
        "ruleIndex": index[f.rule],
        "level": _SARIF_LEVEL[f.severity],
        "message": {"text": f.message},
        "locations": [{"physicalLocation": {
            "artifactLocation": {"uri": f.path.replace("\\", "/")},
            "region": {"startLine": f.line},
        }}],
        "partialFingerprints": {"cppbugs/v1": f.fingerprint},
    } for f in findings]
    json.dump({
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [{
            "tool": {"driver": {
                "name": "cppbugs",
                "version": __version__,
                "informationUri": "https://github.com/thejesh23/cppbugs",
                "rules": rules,
            }},
            "results": results,
        }],
    }, out, indent=2)
    out.write("\n")


def github(findings: List[Finding], out: TextIO = sys.stdout) -> None:
    """GitHub Actions workflow commands: inline annotations on the diff."""
    for f in findings:
        level = "error" if f.severity == "high" else "warning"
        msg = f"{f.message} ({RULES[f.rule].fix})".replace("%", "%25") \
            .replace("\n", "%0A")
        out.write(f"::{level} file={f.path},line={f.line},"
                  f"title=cppbugs {f.rule}::{msg}\n")

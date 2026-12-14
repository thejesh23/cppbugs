"""Ways to narrow findings: a baseline of known bugs, or changed lines."""

from __future__ import annotations

import json
import os
import re
import subprocess
from typing import Dict, Iterable, List, Set

from .engine import Finding

BASELINE_VERSION = 1


def write_baseline(path: str, findings: Iterable[Finding]) -> int:
    entries = sorted(
        ({"fingerprint": f.fingerprint, "path": f.path, "rule": f.rule,
          "code": f.code} for f in findings),
        key=lambda e: (e["path"], e["rule"], e["code"]))
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"version": BASELINE_VERSION, "findings": entries}, fh,
                  indent=2)
        fh.write("\n")
    return len(entries)


def load_baseline(path: str) -> Dict[str, int]:
    """Fingerprint -> how many times it is accepted."""
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    counts: Dict[str, int] = {}
    for entry in data.get("findings", []):
        counts[entry["fingerprint"]] = counts.get(entry["fingerprint"], 0) + 1
    return counts


def apply_baseline(findings: List[Finding],
                   baseline: Dict[str, int]) -> List[Finding]:
    """Drops findings already in the baseline. A fingerprint seen more
    often than the baseline allows is new for the extra copies."""
    left = dict(baseline)
    out = []
    for f in findings:
        if left.get(f.fingerprint, 0) > 0:
            left[f.fingerprint] -= 1
        else:
            out.append(f)
    return out


_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


def changed_lines(ref: str, cwd: str = ".") -> Dict[str, Set[int]]:
    """Lines added or changed since `ref`, keyed by path relative to cwd."""
    diff = subprocess.run(
        ["git", "diff", "--unified=0", "--no-color", "--no-ext-diff",
         "--relative", ref, "--"],
        cwd=cwd, check=True, capture_output=True, text=True).stdout
    result: Dict[str, Set[int]] = {}
    current = None
    for line in diff.splitlines():
        if line.startswith("+++ "):
            name = line[4:]
            current = None if name == "/dev/null" else name[2:]
        elif current and (m := _HUNK.match(line)):
            start, count = int(m.group(1)), int(m.group(2) or 1)
            result.setdefault(os.path.normpath(current), set()).update(
                range(start, start + count))
    return result


def only_changed(findings: List[Finding],
                 changed: Dict[str, Set[int]]) -> List[Finding]:
    return [f for f in findings
            if f.line in changed.get(os.path.normpath(f.path), ())]

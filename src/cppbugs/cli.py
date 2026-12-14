"""Command line: cppbugs [paths] [options]."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from typing import List, Optional

from . import __version__, report
from .engine import DEFAULT_EXCLUDES, analyze_paths, discover
from .filters import (apply_baseline, changed_lines, load_baseline,
                      only_changed, write_baseline)
from .rules import RULES, SEVERITIES, severity_rank


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="cppbugs",
        description="Find likely bugs in C and C++ source code.")
    p.add_argument("paths", nargs="*", default=["."],
                   help="files or directories to scan (default: .)")
    p.add_argument("--min-severity", choices=SEVERITIES, default="medium",
                   help="lowest severity to report (default: medium)")
    p.add_argument("--fail-on", choices=SEVERITIES + ("never",),
                   default="medium",
                   help="exit with 1 if a finding at this severity or above "
                        "is reported (default: medium)")
    p.add_argument("--format", choices=("text", "json", "sarif", "github"),
                   default="text")
    p.add_argument("-o", "--output", help="write the report to this file")
    p.add_argument("--explain", action="store_true",
                   help="say why each finding is a bug and how to fix it")
    p.add_argument("--rules", help="only these rules (comma-separated)")
    p.add_argument("--disable", default="",
                   help="skip these rules (comma-separated)")
    p.add_argument("--exclude", action="append", default=[],
                   metavar="GLOB", help="skip matching paths (repeatable)")
    p.add_argument("--no-default-excludes", action="store_true",
                   help="also scan " + ", ".join(DEFAULT_EXCLUDES))
    p.add_argument("--baseline", metavar="FILE",
                   help="ignore findings recorded in this baseline file")
    p.add_argument("--write-baseline", metavar="FILE",
                   help="record all current findings as known, then exit 0")
    p.add_argument("--diff", metavar="REF",
                   help="only report bugs on lines changed since this git "
                        "ref, e.g. origin/main")
    p.add_argument("-j", "--jobs", type=int, help="parallel workers")
    p.add_argument("--list-rules", action="store_true",
                   help="list every rule and exit")
    p.add_argument("--color", choices=("auto", "always", "never"),
                   default="auto")
    p.add_argument("--version", action="version",
                   version=f"cppbugs {__version__}")
    return p


def _list_rules() -> None:
    for sev in reversed(SEVERITIES):
        print(f"{sev}:")
        for rule in sorted(RULES.values(), key=lambda r: r.id):
            if rule.severity == sev:
                print(f"  {rule.id:24} {rule.title}")
    print("\nSilence one line with  // NOLINT(cppbugs/<rule>)")


def _rule_set(spec: Optional[str], parser) -> set:
    ids = {r.strip() for r in (spec or "").split(",") if r.strip()}
    unknown = ids - set(RULES)
    if unknown:
        parser.error("unknown rule(s): " + ", ".join(sorted(unknown)))
    return ids


def main(argv: Optional[List[str]] = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.list_rules:
        _list_rules()
        return 0

    only = _rule_set(args.rules, parser)
    disabled = _rule_set(args.disable, parser)
    excludes = list(args.exclude)
    if not args.no_default_excludes:
        excludes += DEFAULT_EXCLUDES

    for path in args.paths:
        if not os.path.exists(path):
            parser.error(f"no such file or directory: {path}")
    files = discover(args.paths, excludes)
    findings = analyze_paths(files, args.jobs)

    findings = [f for f in findings
                if (not only or f.rule in only) and f.rule not in disabled]

    if args.write_baseline:
        n = write_baseline(args.write_baseline, findings)
        print(f"Wrote {n} finding(s) to {args.write_baseline}. Future runs "
              f"with --baseline {args.write_baseline} report only new ones.",
              file=sys.stderr)
        return 0

    floor = severity_rank(args.min_severity)
    findings = [f for f in findings if severity_rank(f.severity) >= floor]
    if args.baseline:
        findings = apply_baseline(findings, load_baseline(args.baseline))
    if args.diff:
        try:
            findings = only_changed(findings, changed_lines(args.diff))
        except subprocess.CalledProcessError as exc:
            parser.error(f"git diff {args.diff} failed: "
                         f"{(exc.stderr or '').strip()}")
    findings.sort(key=lambda f: (-severity_rank(f.severity), f.path, f.line))

    out = open(args.output, "w", encoding="utf-8") if args.output \
        else sys.stdout
    try:
        if args.format == "text":
            color = args.color == "always" or (
                args.color == "auto" and out.isatty()
                and not os.environ.get("NO_COLOR"))
            report.text(findings, out, color, args.explain)
            if not files:
                print("(no C/C++ files found)", file=sys.stderr)
        elif args.format == "json":
            report.to_json(findings, out)
        elif args.format == "sarif":
            report.sarif(findings, out)
        else:
            report.github(findings, out)
    finally:
        if out is not sys.stdout:
            out.close()

    if args.fail_on == "never":
        return 0
    bar = severity_rank(args.fail_on)
    return 1 if any(severity_rank(f.severity) >= bar for f in findings) \
        else 0


if __name__ == "__main__":
    sys.exit(main())

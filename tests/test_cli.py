"""End-to-end: the command line, baselines, git diff mode and SARIF."""

import json
import subprocess

import pytest

from cppbugs.cli import main

BUGGY = "void f(int x) {\n  if (x = 3) {}\n}\n"
LOW_ONLY = "void f(char* s) {\n  char* t = strtok(s, \",\");\n}\n"


@pytest.fixture
def project(tmp_path, monkeypatch):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.cc").write_text(BUGGY)
    (tmp_path / "build").mkdir()
    (tmp_path / "build" / "gen.cc").write_text(BUGGY)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_reports_and_fails(project, capsys):
    assert main(["src"]) == 1
    out = capsys.readouterr().out
    assert "src/a.cc:2: high [assign-in-condition]" in out
    assert "1 possible bug (1 high)" in out


def test_build_dir_skipped_by_default(project, capsys):
    main(["."])
    out = capsys.readouterr().out
    assert "gen.cc" not in out
    main([".", "--no-default-excludes"])
    assert "gen.cc" in capsys.readouterr().out


def test_clean_code_passes(project, capsys):
    (project / "src" / "a.cc").write_text("int f(int x) { return x + 1; }\n")
    assert main(["src"]) == 0
    assert "No bugs found." in capsys.readouterr().out


def test_min_severity_and_fail_on(project, capsys):
    (project / "src" / "a.cc").write_text(LOW_ONLY)
    assert main(["src"]) == 0  # low is hidden by default
    assert main(["src", "--min-severity", "low"]) == 0  # shown, no failure
    assert "thread-unsafe-fn" in capsys.readouterr().out
    assert main(["src", "--min-severity", "low", "--fail-on", "low"]) == 1


def test_explain(project, capsys):
    main(["src", "--explain"])
    out = capsys.readouterr().out
    assert "why:" in out and "fix:" in out


def test_rules_and_disable(project, capsys):
    assert main(["src", "--disable", "assign-in-condition"]) == 0
    assert main(["src", "--rules", "gets"]) == 0
    with pytest.raises(SystemExit):
        main(["src", "--rules", "no-such-rule"])


def test_json(project, capsys):
    main(["src", "--format", "json"])
    [finding] = json.loads(capsys.readouterr().out)
    assert finding["rule"] == "assign-in-condition"
    assert finding["line"] == 2
    assert len(finding["fingerprint"]) == 16


def test_sarif(project, capsys):
    main(["src", "--format", "sarif"])
    sarif = json.loads(capsys.readouterr().out)
    run = sarif["runs"][0]
    assert sarif["version"] == "2.1.0"
    assert run["tool"]["driver"]["name"] == "cppbugs"
    assert run["tool"]["driver"]["rules"][0]["id"] == "assign-in-condition"
    result = run["results"][0]
    assert result["level"] == "error"
    loc = result["locations"][0]["physicalLocation"]
    assert loc["artifactLocation"]["uri"] == "src/a.cc"
    assert loc["region"]["startLine"] == 2


def test_github_annotations(project, capsys):
    main(["src", "--format", "github"])
    out = capsys.readouterr().out
    assert out.startswith("::error file=src/a.cc,line=2,")


def test_baseline_hides_known_bugs_only(project, capsys):
    assert main(["src", "--write-baseline", "baseline.json"]) == 0
    assert main(["src", "--baseline", "baseline.json"]) == 0
    # Moving the known bug down a few lines keeps it known.
    (project / "src" / "a.cc").write_text("\n\n" + BUGGY)
    assert main(["src", "--baseline", "baseline.json"]) == 0
    # A new bug is still reported.
    (project / "src" / "a.cc").write_text(
        BUGGY + "void g(int y) {\n  y = y;\n}\n")
    capsys.readouterr()
    assert main(["src", "--baseline", "baseline.json"]) == 1
    out = capsys.readouterr().out
    assert "self-assign" in out and "assign-in-condition" not in out


def _git(*args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t",
                    *args], check=True, capture_output=True)


def test_diff_reports_changed_lines_only(project, capsys):
    _git("init", "-q")
    _git("add", "-A")
    _git("commit", "-qm", "start")
    with open("src/a.cc", "a") as fh:
        fh.write("void g(int y) {\n  y = y;\n}\n")
    capsys.readouterr()
    assert main(["src", "--diff", "HEAD"]) == 1
    out = capsys.readouterr().out
    assert "self-assign" in out and "assign-in-condition" not in out


def test_list_rules(capsys):
    assert main(["--list-rules"]) == 0
    assert "assign-in-condition" in capsys.readouterr().out


def test_missing_path():
    with pytest.raises(SystemExit):
        main(["does/not/exist"])


def test_parallel_matches_serial(tmp_path):
    from cppbugs.engine import analyze_paths
    files = []
    for i in range(12):
        p = tmp_path / f"f{i}.cc"
        p.write_text(BUGGY)
        files.append(str(p))
    serial = analyze_paths(files, jobs=1)
    parallel = analyze_paths(files, jobs=4)
    assert [f.to_dict() for f in serial] == [f.to_dict() for f in parallel]

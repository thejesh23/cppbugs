# cppbugs

Find likely bugs in C and C++ code: conditions that assign instead of compare,
buffers sized with the wrong `sizeof`, locks released at once, `std::remove`
without `erase`, `new[]` freed with `delete`, and more.

It reports bugs, not style. It doesn't comment on spacing, naming or brace
placement. Each finding comes with why it is a bug and how to fix it.

```text
$ cppbugs examples/
examples/buggy.cc:12: high [assign-in-condition] 'mode = 2' assigns inside if(); did you mean ==?
    if (mode = 2) {
examples/buggy.cc:18: high [unnamed-lock] this lock has no name, so 'mu' is not locked after this line.
    std::lock_guard<std::mutex>(mu);
examples/buggy.cc:21: high [loop-var-mismatch] loop starts and steps 'j' but tests 'i'.
    for (size_t j = 0; i < values.size(); ++j) {
examples/buggy.cc:35: high [new-delete-mismatch] 'counts' was allocated with new[] but freed with delete.
    delete counts;
...
12 possible bugs (10 high, 2 medium)
```

It needs no build: no compile database and no compiler flags. Point it at
a folder and it reads the source.

## Install

```bash
pip install git+https://github.com/thejesh23/cppbugs
```

Python 3.9 or newer, on Linux, macOS or Windows.

## Use

```bash
cppbugs                       # scan the current folder
cppbugs src include           # scan these folders
cppbugs src --explain         # add why it's a bug and how to fix it
cppbugs --diff origin/main    # only bugs on lines you changed
cppbugs --list-rules          # every rule, by severity
```

| Option | What it does |
| --- | --- |
| `--min-severity low\|medium\|high` | Lowest severity shown. Default `medium`. |
| `--fail-on low\|medium\|high\|never` | Exit 1 when a finding at this level or above is shown. Default `medium`. |
| `--format text\|json\|sarif\|github` | `sarif` feeds GitHub code scanning; `github` prints inline PR annotations. |
| `--diff REF` | Only report bugs on lines added or changed since `REF`. |
| `--write-baseline FILE` / `--baseline FILE` | Record today's findings, then report only new ones. |
| `--rules a,b` / `--disable a,b` | Run only, or skip, some rules. |
| `--exclude GLOB` | Skip paths. `build`, `third_party`, `vendor`, `external`, `.git` and similar are skipped unless you pass `--no-default-excludes`. |
| `-j N` | Parallel workers (default: one per CPU). |

### Adopting it on a large codebase

An old codebase may have hundreds of findings. Record them once, fix them when
you can, and stop new ones today:

```bash
cppbugs --write-baseline .cppbugs-baseline.json
git add .cppbugs-baseline.json
cppbugs --baseline .cppbugs-baseline.json   # only new bugs from now on
```

Baseline entries match on file, rule and line text, not line number, so edits
elsewhere in the file don't bring old findings back.

### Silencing one line

```cpp
while (node = node->next)  // NOLINT(cppbugs/assign-in-condition)
```

## GitHub Action

```yaml
on: pull_request
jobs:
  cppbugs:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: thejesh23/cppbugs@main
        with:
          paths: src include
```

On pull requests it reports only bugs on changed lines, as annotations on the
diff, and fails the check at `medium` or above. Inputs: `paths`,
`min-severity`, `fail-on`, `baseline`, `only-changed` (default `true`) and
`sarif` (a file to write for `github/codeql-action/upload-sarif`).

## Rules

**High:** usually a real bug.

| Rule | Catches |
| --- | --- |
| `assign-in-condition` | `if (x = 3)` |
| `empty-body` | `if (ok);` followed by a block |
| `self-assign` | `x = x;` |
| `self-compare` | `a < a`, `n == n` on non-floating values |
| `bitwise-precedence` | `flags & MASK == 0` |
| `loop-var-mismatch` | `for (j = 0; i < n; ++j)` inside a loop over `i` |
| `remove-without-erase` | `std::remove(v.begin(), v.end(), x);` on its own |
| `empty-instead-of-clear` | `v.empty();` as a statement |
| `unnamed-lock` | `std::lock_guard<std::mutex>(m);` |
| `new-delete-mismatch` | `new T[n]` freed with `delete`, or the reverse |
| `sizeof-pointer` | `memset(p, 0, sizeof(p))` where `p` is a pointer |
| `strlen-no-terminator` | `malloc(strlen(s))` |
| `memset-swapped-args` | `memset(p, n, 0)` |
| `format-string` | `printf(user_text)` |
| `gets` | `gets(buf)` |
| `pointer-increment` | `*count++;` meant `(*count)++` |
| `self-init-member` | `x_(x_)` in a constructor |
| `null-string` | `std::string s = NULL;` |

**Medium:** often a bug, sometimes deliberate.

| Rule | Catches |
| --- | --- |
| `duplicate-operand` | `ready && ready` |
| `identical-branches` | `c ? 1 : 1` |
| `not-precedence` | `!count == 5` |
| `unsigned-compare` | `v.size() < 0` |
| `size-minus-one` | `i < v.size() - 1` with no emptiness check above |
| `int-division` | `double half = 1 / 2;` |
| `catch-by-value` | `catch (std::exception e)` |
| `unbounded-sprintf` | `sprintf` with `%s` |
| `unbounded-strcpy` | `strcpy`/`strcat` from a variable |
| `dangling-member-ref` | `const std::string&` members |

**Low** (hidden unless `--min-severity low`): non-thread-safe functions such
as `strtok`, variable-length arrays, numeric `sprintf`, non-`explicit`
constructors, missing standard includes, global `std::string` objects.

## On real code

Tested on 14 open-source projects, about 4.5 million lines of C and C++
(curl, redis, vim, nginx, tmux, tcpdump, leveldb, fmt, spdlog, nlohmann/json,
imgui, tinyxml2, bullet3, assimp). It found, among others:

- `new[]` freed with `delete` in bullet3 (`PhysicsServerCommandProcessor.cpp`,
  `SimpleSocket.cpp`)
- `size() && size()` with the same operand twice, and `c ? 1 : 1` ternaries,
  in bullet3
- a `printf(msg)` wrapper in bullet3 that passes its argument as the format

Each false alarm found during that testing became a test case, so the same
code isn't reported again. A full scan of all 14 projects takes about 90
seconds on a laptop.

## Limits

cppbugs reads source text line by line. It doesn't compile the code, so it
doesn't know types across files, follow macros, or track values through a
function. That makes it fast and easy to run anywhere, and it means:

- It misses bugs that need type or flow knowledge. Run it alongside your
  compiler's warnings (`-Wall -Wextra`) and sanitizers, not instead of them.
- Some findings are deliberate code. Silence them with `NOLINT` or the baseline.

## Develop

```bash
python -m venv .venv && .venv/bin/pip install -e ".[test]"
.venv/bin/pytest
```

New rule: add it to `src/cppbugs/rules.py`, write the check in
`src/cppbugs/checks.py`, and add cases it must flag and must not flag in
`tests/test_checks.py`.

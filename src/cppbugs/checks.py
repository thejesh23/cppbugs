"""Bug checks run on every line, after comments and string contents are
removed. Each check has the signature (filename, clean_lines, linenum, error)
and reports with error(filename, linenum, "cppbugs/<rule>", confidence, msg).
"""

from __future__ import annotations

import re
from typing import Callable, Dict, List, Optional, Set, Tuple

ErrorFn = Callable[[str, int, str, int, str], None]

_IDENT = r"[A-Za-z_]\w*"
# a, a.b, a->b, a::b, a[0], this->a
_LVALUE = rf"{_IDENT}(?:(?:\.|->|::){_IDENT}|\[\w+\])*"
_MAX_SPAN_LINES = 20


def _report(error: ErrorFn, filename: str, linenum: int, rule: str,
            message: str, confidence: int = 4) -> None:
    error(filename, linenum, "cppbugs/" + rule, confidence, message)


def _paren_span(clean_lines, linenum: int, pos: int
                ) -> Optional[Tuple[str, int, str]]:
    """Given an opening ( at lines[linenum][pos], returns
    (text inside the parens, line of the closing paren, text after it)."""
    depth = 0
    parts: List[str] = []
    last = min(clean_lines.NumLines(), linenum + _MAX_SPAN_LINES)
    for n in range(linenum, last):
        line = clean_lines.elided[n]
        start = pos if n == linenum else 0
        for i in range(start, len(line)):
            c = line[i]
            if c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
                if depth == 0:
                    parts.append(line[start:i])
                    inner = " ".join(parts)[1:]  # drop the opening (
                    return inner, n, line[i + 1:]
        parts.append(line[start:])
    return None


def _split_top(text: str, sep: str) -> List[str]:
    """Splits text on sep where it is outside (), [] and {}."""
    out, depth, cur = [], 0, []
    for c in text:
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
        if c == sep and depth == 0:
            out.append("".join(cur))
            cur = []
        else:
            cur.append(c)
    out.append("".join(cur))
    return out


def _top_level_assign(text: str) -> Optional[int]:
    """Index of a lone = outside brackets in text, or None."""
    depth = 0
    for i, c in enumerate(text):
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
        elif c == "=" and depth == 0:
            before = text[i - 1] if i else ""
            after = text[i + 1] if i + 1 < len(text) else ""
            if after == "=" or before in "=!<>+-*/%&|^~":
                continue
            return i
    return None


def _is_declaration(lhs: str) -> bool:
    """True for 'auto x', 'const T* const p', 'Foo& f': a type, then a
    name. False for expressions such as 'x', 'a.b', 'p->q', 'v[i]'."""
    lhs = lhs.strip()
    if re.match(r"(?:const|constexpr|auto|static|unsigned|signed|struct)\b",
                lhs):
        return True
    if re.search(r"\.|->|\[|\(", lhs):
        return False
    return len([t for t in re.split(r"[\s*&]+", lhs) if t]) >= 2


# --- assignment in if/while condition --------------------------------------

def check_assign_in_condition(filename, clean_lines, linenum, error):
    line = clean_lines.elided[linenum]
    for m in re.finditer(r"\b(if|while)\s*(\()", line):
        span = _paren_span(clean_lines, linenum, m.start(2))
        if not span:
            continue
        cond = _split_top(span[0], ";")[-1]  # C++17 if (init; cond)
        if len(_split_top(cond, ",")) > 1:
            continue  # comma expression: the last operand decides
        idx = _top_level_assign(cond)
        if idx is None:
            continue
        if _is_declaration(cond[:idx]):
            continue  # if (auto x = f()) declares, not assigns
        rhs = cond[idx + 1:].strip()
        if not re.fullmatch(rf"-?(?:{_LVALUE}|\d[\w.]*|true|false|"
                            r"nullptr|NULL)", rhs):
            continue  # while (p = next()) is a common deliberate idiom
        _report(error, filename, linenum, "assign-in-condition",
                f"'{cond.strip()}' assigns inside {m.group(1)}(); "
                "did you mean ==?", 5)


# --- if (...); / for (...); / while (...); ----------------------------------

def check_empty_body(filename, clean_lines, linenum, error):
    line = clean_lines.elided[linenum]
    for m in re.finditer(r"\b(if|for|while)\s*(\()", line):
        keyword = m.group(1)
        if keyword == "while":
            before = line[:m.start()].strip()
            prev = _prev_code_line(clean_lines, linenum)
            if before.endswith("}") or (not before and prev.endswith("}")):
                continue  # do { ... } while (x);
        span = _paren_span(clean_lines, linenum, m.start(2))
        if not span:
            continue
        _, end_line, rest = span
        if not re.match(r"\s*;", rest) or in_macro(clean_lines, linenum):
            continue
        if _next_code_line(clean_lines, end_line).startswith("else"):
            continue  # if (a) ; else ... chains with an empty case
        if keyword != "if":
            # An empty loop body on purpose is usually written {} or on
            # its own line; a ; straight after a loop header is suspicious
            # only if a block follows.
            nxt = _next_code_line(clean_lines, end_line)
            if not nxt.startswith("{"):
                continue
        _report(error, filename, linenum, "empty-body",
                f"';' right after {keyword} (...) is the whole body.", 5)


def in_macro(clean_lines, linenum: int) -> bool:
    """True if the line is part of a #define, continued with backslashes."""
    n = linenum
    while n > 0 and clean_lines.lines[n - 1].rstrip().endswith("\\"):
        n -= 1
    return clean_lines.lines[n].lstrip().startswith("#")


def _prev_code_line(clean_lines, linenum: int) -> str:
    for n in range(linenum - 1, max(-1, linenum - 10), -1):
        text = clean_lines.elided[n].strip()
        if text:
            return text
    return ""


def _next_code_line(clean_lines, linenum: int) -> str:
    for n in range(linenum + 1,
                   min(clean_lines.NumLines(), linenum + 10)):
        text = clean_lines.elided[n].strip()
        if text:
            return text
    return ""


# --- x = x; and x == x ------------------------------------------------------

_SELF_ASSIGN = re.compile(
    rf"(?:^|[;{{}}]|\b(?:else|do)\b)\s*({_LVALUE})\s*=(?!=)\s*({_LVALUE})\s*;")
# An operand must be a whole sub-expression: it starts after (, a comma,
# &&, ||, ?, an assignment or "return", and ends before ), ;, a comma,
# &&, || or ?. That keeps "0 <= x && x < 9" from reading as "x && x".
_START = r"(?:^|[(,;?{]|(?<![=!<>:])[=:](?!:)|&&|\|\||\breturn\b)\s*"
_END = r"\s*(?=$|[),;?}]|&&|\|\|)"
_SELF_COMPARE = re.compile(
    rf"{_START}({_LVALUE})\s*(==|!=|<=|>=|<|>)\s*({_LVALUE}){_END}")
_DUP_OPERAND = re.compile(
    rf"{_START}(!?{_LVALUE}(?:\(\))?)\s*(&&|\|\|)\s*"
    rf"(!?{_LVALUE}(?:\(\))?){_END}")
# Tests compare and assign objects with themselves on purpose.
_TEST_PATH = re.compile(
    r"(?:^|[/\\])(?:tests?|testing|unittests?|benchmarks?|examples?|docs?)"
    r"[/\\]|"
    r"(?:_test|_unittest|_tests|test_)[^/\\]*$|[/\\]test_[^/\\]*$")


def is_test_file(filename: str) -> bool:
    return bool(_TEST_PATH.search(filename))


def check_self_assign(filename, clean_lines, linenum, error):
    if is_test_file(filename):
        return
    line = clean_lines.elided[linenum]
    for m in _SELF_ASSIGN.finditer(line):
        if m.group(1) == m.group(2) and not _declared_volatile(
                clean_lines, linenum, m.group(1)):
            _report(error, filename, linenum, "self-assign",
                    f"'{m.group(1)}' is assigned to itself.", 5)


def _declared_volatile(clean_lines, linenum: int, name: str) -> bool:
    probe = re.compile(rf"\bvolatile\b[^;]*\b{re.escape(name)}\b")
    return any(probe.search(clean_lines.elided[n])
               for n in range(max(0, linenum - 30), linenum))


_FLOAT_TYPE = re.compile(r"float|double|real|scalar", re.IGNORECASE)


def _is_floating(clean_lines, linenum: int, name: str) -> bool:
    probe = re.compile(rf"\b([\w:]+)\s*[&*]?\s*\b{re.escape(name)}\s*[=;,)]")
    for n in range(linenum, max(-1, linenum - 200), -1):
        for m in probe.finditer(clean_lines.elided[n]):
            if _FLOAT_TYPE.search(m.group(1)):
                return True
    return False


def check_self_compare(filename, clean_lines, linenum, error):
    if is_test_file(filename):
        return
    line = clean_lines.elided[linenum]
    if re.match(r"\s*(template|#)", line):
        return
    for m in _SELF_COMPARE.finditer(line):
        left, op, right = m.groups()
        if left != right or op == "!=":  # x != x is the usual NaN test
            continue
        if op in ("<", ">") and re.search(r"\btemplate\b|<\s*\w+\s*>", line):
            continue
        if op == "==" and _is_floating(clean_lines, linenum, left):
            continue  # x == x is the usual "not NaN" test
        hint = " (for a NaN test use std::isnan)" if op == "==" else ""
        _report(error, filename, linenum, "self-compare",
                f"'{left} {op} {right}' compares a value with itself{hint}.",
                5 if op not in ("==", "!=") else 4)


def check_duplicate_operand(filename, clean_lines, linenum, error):
    line = clean_lines.elided[linenum]
    for m in _DUP_OPERAND.finditer(line):
        left, op, right = m.groups()
        if left == right:
            _report(error, filename, linenum, "duplicate-operand",
                    f"'{left}' appears on both sides of {op}.", 4)


_TERNARY = re.compile(
    rf"\?\s*({_LVALUE}|\d+|-?\d+\.\d+|true|false|nullptr)\s*:"
    rf"(?!:)\s*({_LVALUE}|\d+|-?\d+\.\d+|true|false|nullptr)\s*[;),]")


def check_identical_branches(filename, clean_lines, linenum, error):
    if in_macro(clean_lines, linenum):
        return  # x ? NULL : NULL in a macro runs x for its side effect
    line = clean_lines.elided[linenum]
    for m in _TERNARY.finditer(line):
        if m.group(1) == m.group(2):
            _report(error, filename, linenum, "identical-branches",
                    f"both branches of ?: are '{m.group(1)}'.", 4)


# --- operator precedence ----------------------------------------------------

_BITWISE_THEN_EQ = re.compile(
    rf"(\w+|[)\]])\s*(?<![&|])([&|^])(?![&|=])\s*(?:{_LVALUE}|\d\w*)\s*(==|!=)")
_EQ_THEN_BITWISE = re.compile(
    rf"()(==|!=)\s*(?:{_LVALUE}|\d\w*)\s*(?<![&|])([&|^])(?![&|=])\s*[\w(]")


_KEYWORDS = {"return", "case", "throw", "else", "do", "co_return", "sizeof",
             "delete", "new"}


def check_bitwise_precedence(filename, clean_lines, linenum, error):
    line = clean_lines.elided[linenum]
    if re.match(r"\s*#", line):
        return
    m = _BITWISE_THEN_EQ.search(line)
    if m and m.group(1) not in _KEYWORDS and not re.search(
            r"[*&]\s*\)\s*$", line[:m.start(2)]):
        bit, eq = m.group(2), m.group(3)
    else:
        m = _EQ_THEN_BITWISE.search(line)
        if not m:
            return
        eq, bit = m.group(2), m.group(3)
    # Skip declarations such as "Foo& operator==" or "T& x".
    if "operator" in line:
        return
    _report(error, filename, linenum, "bitwise-precedence",
            f"'{bit}' is evaluated after '{eq}'; add parentheses around "
            f"the '{bit}' expression.", 4)


_NOT_COMPARE = re.compile(
    rf"(?:^|[(,;?]|(?<![=!<>])=|&&|\|\||\breturn\b)\s*!(?!=)\s*({_LVALUE}(?:\([^()]*\))?)\s*"
    r"(==|!=|<=|>=)(?!=)")


def check_not_precedence(filename, clean_lines, linenum, error):
    line = clean_lines.elided[linenum]
    m = _NOT_COMPARE.search(line)
    if m and "operator" not in m.group(1) \
            and not re.match(r"\s*!", line[m.end():]):  # !a == !b is fine
        _report(error, filename, linenum, "not-precedence",
                f"'!{m.group(1)} {m.group(2)} ...' negates "
                f"'{m.group(1)}' first, then compares the bool; wrong unless "
                "the other side is a bool too.", 3)


# --- for loops --------------------------------------------------------------

_STEP = re.compile(
    rf"^\s*(?:(?:\+\+|--)\s*({_IDENT})|({_IDENT})\s*(?:\+\+|--|[+\-*]=))")
_COND_VAR = re.compile(rf"^\s*({_IDENT})\s*(?:<=|>=|<|>|!=)")
_INIT_VAR = re.compile(
    rf"^\s*(?:[\w:<>]+[\s*&]+)?({_IDENT})\s*(?:=|\{{|\()")


def check_loop_var_mismatch(filename, clean_lines, linenum, error):
    line = clean_lines.elided[linenum]
    for m in re.finditer(r"\bfor\s*(\()", line):
        span = _paren_span(clean_lines, linenum, m.start(1))
        if not span:
            continue
        parts = _split_top(span[0], ";")
        if len(parts) != 3:
            continue  # range-for or unusual header
        init, cond, step = parts
        if len(_split_top(init, ",")) > 1 or len(_split_top(step, ",")) > 1:
            continue  # several loop variables
        mi, mc, ms = (_INIT_VAR.match(init), _COND_VAR.match(cond),
                      _STEP.match(step))
        if not (mi and mc and ms):
            continue
        iv, cv = mi.group(1), mc.group(1)
        sv = ms.group(1) or ms.group(2)
        cond_names = set(re.findall(_IDENT, cond))
        init_names = set(re.findall(_IDENT, init))
        outer = _enclosing_loop_vars(clean_lines, linenum)
        if iv == sv and iv not in cond_names and cv in outer:
            _report(error, filename, linenum, "loop-var-mismatch",
                    f"loop starts and steps '{iv}' but tests '{cv}'.", 5)
        elif iv == cv and sv != iv and sv not in init_names \
                and sv not in cond_names and sv in outer:
            _report(error, filename, linenum, "loop-var-mismatch",
                    f"loop starts and tests '{iv}' but steps '{sv}'.", 5)


def _enclosing_loop_vars(clean_lines, linenum: int) -> Set[str]:
    """Variables started by for loops in the 40 lines above: the names a
    copy-pasted inner loop gets wrong."""
    names: Set[str] = set()
    for n in range(max(0, linenum - 40), linenum):
        for m in re.finditer(r"\bfor\s*\(([^;]*);", clean_lines.elided[n]):
            for part in _split_top(m.group(1), ","):
                mi = _INIT_VAR.match(part)
                if mi:
                    names.add(mi.group(1))
    return names


# --- unsigned sizes ---------------------------------------------------------

_SIZE_CALL = r"[\w.\->\[\]]+\s*(?:\.|->)\s*(?:size|length)\s*\(\s*\)"


def check_unsigned_compare(filename, clean_lines, linenum, error):
    line = clean_lines.elided[linenum]
    m = (re.search(rf"({_SIZE_CALL})\s*(<\s*0|>=\s*0)(?![\w.])", line)
         or re.search(rf"(?<![\w.])(0\s*>|0\s*<=)\s*({_SIZE_CALL})", line))
    if m:
        always = "false" if re.search(r"<\s*0|0\s*>", m.group(0)) else "true"
        _report(error, filename, linenum, "unsigned-compare",
                f"'{m.group(0).strip()}' is always {always}: "
                "sizes are unsigned.", 5)


def check_size_minus_one(filename, clean_lines, linenum, error):
    line = clean_lines.elided[linenum]
    for m in re.finditer(r"\bfor\s*(\()", line):
        span = _paren_span(clean_lines, linenum, m.start(1))
        if not span:
            continue
        parts = _split_top(span[0], ";")
        if len(parts) != 3:
            continue
        mm = re.search(rf"<=?\s*({_SIZE_CALL})\s*-\s*\d+(?![\w.])",
                       parts[1])
        if mm and not _emptiness_checked(clean_lines, linenum, mm.group(1)):
            _report(error, filename, linenum, "size-minus-one",
                    f"'{mm.group(1)} - ...' wraps around to a huge value "
                    "when the container is empty.", 3)


def _emptiness_checked(clean_lines, linenum: int, size_call: str) -> bool:
    container = re.sub(r"\s*(?:\.|->)\s*(?:size|length)\s*\(\s*\)$", "",
                       size_call).strip()
    probe = re.compile(
        re.escape(container) + r"\s*(?:\.|->)\s*(?:empty\s*\(|"
        r"(?:size|length)\s*\(\s*\)\s*(?:==|!=|>|>=|<|<=))")
    for n in range(max(0, linenum - 60), linenum):
        if probe.search(clean_lines.elided[n]):
            return True
    return False


_INT_DIV = re.compile(
    rf"\b(?:float|double|long double)\s+{_IDENT}\s*=\s*\(?\s*(\d+)\s*/\s*"
    r"(\d+)\s*\)?\s*;")


def check_int_division(filename, clean_lines, linenum, error):
    line = clean_lines.elided[linenum]
    m = _INT_DIV.search(line)
    if m and int(m.group(2)) != 0 and int(m.group(1)) % int(m.group(2)):
        _report(error, filename, linenum, "int-division",
                f"{m.group(1)} / {m.group(2)} is integer division and "
                "truncates before conversion.", 5)


# --- standard library misuse ------------------------------------------------

def check_remove_without_erase(filename, clean_lines, linenum, error):
    line = clean_lines.elided[linenum]
    m = re.match(r"\s*(?:std::(?:ranges::)?)?(remove|remove_if|unique)\s*\(",
                 line)
    if not m:
        return
    span = _paren_span(clean_lines, linenum, line.index("(", m.start(1)))
    if span and len(_split_top(span[0], ",")) < 2:
        return  # std::remove("file") deletes a file
    explicit_std = line.lstrip().startswith("std::")
    if not explicit_std and not re.search(r"\bbegin\s*\(", line):
        return  # the C remove("file") or a user function
    _report(error, filename, linenum, "remove-without-erase",
            f"std::{m.group(1)} does not shrink the container; its result "
            "must be passed to erase().", 5)


def check_empty_instead_of_clear(filename, clean_lines, linenum, error):
    line = clean_lines.elided[linenum]
    m = re.match(rf"\s*({_LVALUE}(?:\(\))?)\s*(?:\.|->)\s*empty\s*\(\s*\)"
                 r"\s*;", line)
    if m:
        _report(error, filename, linenum, "empty-instead-of-clear",
                f"'{m.group(1)}.empty()' as a statement does nothing; "
                "did you mean clear()?", 5)


_LOCKS = r"(?:lock_guard|unique_lock|scoped_lock|shared_lock)"


def check_unnamed_lock(filename, clean_lines, linenum, error):
    line = clean_lines.elided[linenum]
    m = re.match(rf"\s*(?:std::)?{_LOCKS}\s*(?:<[^;]*?>)?\s*[({{]\s*"
                 rf"({_LVALUE})\s*[)}}]\s*;", line)
    if m:
        _report(error, filename, linenum, "unnamed-lock",
                f"this lock has no name, so '{m.group(1)}' is not locked "
                "after this line.", 5)


_BUILTIN_TYPES = {"int", "long", "short", "char", "unsigned", "signed",
                  "bool", "float", "double", "size_t", "int32_t", "int64_t",
                  "uint32_t", "uint64_t", "void"}


def check_catch_by_value(filename, clean_lines, linenum, error):
    line = clean_lines.elided[linenum]
    m = re.search(r"\bcatch\s*\(\s*(?:const\s+)?([\w:]+(?:<[^()]*>)?)"
                  rf"\s+({_IDENT})?\s*\)", line)
    if not m:
        return
    type_name = m.group(1)
    if type_name.split("::")[-1] in _BUILTIN_TYPES:
        return
    _report(error, filename, linenum, "catch-by-value",
            f"'{type_name}' is caught by value and may be sliced; "
            "catch by const reference.", 4)


def check_null_string(filename, clean_lines, linenum, error):
    line = clean_lines.elided[linenum]
    m = re.search(rf"\b(?:std::)?(?:w?string)\s+{_IDENT}\s*(?:=|\(|\{{)\s*"
                  r"(NULL|nullptr|0)\s*[);}]", line)
    if m:
        _report(error, filename, linenum, "null-string",
                f"std::string built from {m.group(1)} dereferences "
                "a null pointer.", 5)


def check_gets(filename, clean_lines, linenum, error):
    line = clean_lines.elided[linenum]
    if re.search(r"(?<![\w.>])(?:std::)?gets\s*\(", line):
        _report(error, filename, linenum, "gets",
                "gets() cannot limit how much it reads.", 5)


def check_strlen_no_terminator(filename, clean_lines, linenum, error):
    line = clean_lines.elided[linenum]
    m = (re.search(r"\b(malloc|alloca)\s*\(\s*(strlen\s*\([^()]*\))\s*\)",
                   line)
         or re.search(r"\b(new)\s+char\s*\[\s*(strlen\s*\([^()]*\))\s*\]",
                      line))
    if m:
        _report(error, filename, linenum, "strlen-no-terminator",
                f"{m.group(1)} with {m.group(2)} leaves no room for "
                "the '\\0'.", 5)


# --- checks that need the whole file ----------------------------------------

class _FileFacts:
    """Facts gathered once per file: pointer and array names, and where
    each name was last allocated with new or new[]."""

    def __init__(self, clean_lines):
        # name -> [(line, kind)] in file order; kind is "ptr", "arr" or
        # "other" (a plain value, which may be a typedef'd array).
        self.decls: Dict[str, List[Tuple[int, str]]] = {}
        self.allocs: Dict[str, List[Tuple[int, bool]]] = {}
        ptr_decl = re.compile(
            r"(?:^|[(,;{])\s*(?:(?:const|static|struct|unsigned|signed|"
            r"volatile)\s+)*([\w:]+)(?:<[^;()]*>)?\s*\*+\s*(?:const\s+)?"
            rf"({_IDENT})\s*(?=[=;,)])")
        arr_decl = re.compile(rf"\b[\w:]+\s+({_IDENT})\s*\[")
        val_decl = re.compile(
            r"(?:^|[(,;{])\s*(?:(?:const|static|struct|unsigned|signed|"
            r"volatile)\s+)*([\w:]+)(?:<[^;()]*>)?\s+"
            rf"({_IDENT})\s*(?=[=;,)])")
        alloc = re.compile(rf"\b({_IDENT})\s*=\s*new\b(?:\s*\([^)]*\))?"
                           r"\s*([\w:<>\s*]+?)\s*(\[|\(|\{|;)")
        for n in range(clean_lines.NumLines()):
            line = clean_lines.elided[n]
            for m in ptr_decl.finditer(line):
                if m.group(1) not in _KEYWORDS:
                    self.decls.setdefault(m.group(2), []).append((n, "ptr"))
            for m in arr_decl.finditer(line):
                if not re.search(r"\bdelete\s*$", line[:m.start(1)]):
                    self.decls.setdefault(m.group(1), []).append((n, "arr"))
            for m in val_decl.finditer(line):
                if m.group(1) not in _KEYWORDS:
                    self.decls.setdefault(m.group(2), []).append(
                        (n, "other"))
            for m in alloc.finditer(line):
                self.allocs.setdefault(m.group(1), []).append(
                    (n, m.group(3) == "["))

    def is_pointer(self, name: str, at: int) -> bool:
        """Whether the closest declaration of name at or above line `at`
        declares a pointer, with no array declaration of the same name in
        the 100 lines above (#ifdef branches often declare both)."""
        kind = None
        for n, k in self.decls.get(name, []):
            if n <= at:
                kind = k
        if kind != "ptr":
            return False
        return not any(k == "arr" and at - 100 <= n <= at
                       for n, k in self.decls.get(name, []))

    def last_alloc(self, name: str, before: int) -> Optional[bool]:
        """True if name was last allocated with new[], False if with new,
        None if unknown."""
        found, at = None, -1
        for n, is_array in self.allocs.get(name, []):
            if n < before:
                found, at = is_array, n
        if any(at < n < before for n, _ in self.decls.get(name, [])):
            return None  # declared again since: a different variable
        return found


def _facts(clean_lines) -> _FileFacts:
    facts = getattr(clean_lines, "_cppbugs_facts", None)
    if facts is None:
        facts = _FileFacts(clean_lines)
        clean_lines._cppbugs_facts = facts
    return facts


_MEM_CALL = re.compile(
    r"\b(memset|memcpy|memmove|memcmp|bzero|strncpy|strncat|snprintf|fgets|"
    r"read|write|fread|fwrite)\s*\(")


def check_sizeof_pointer(filename, clean_lines, linenum, error):
    line = clean_lines.elided[linenum]
    m = _MEM_CALL.search(line)
    if not m:
        return
    span = _paren_span(clean_lines, linenum, m.end() - 1)
    if not span:
        return
    facts = _facts(clean_lines)
    args = [a.strip() for a in _split_top(span[0], ",")]
    for s in re.finditer(rf"\bsizeof\s*(?:\(\s*({_IDENT})\s*\)|\s({_IDENT}))",
                         span[0]):
        name = s.group(1) or s.group(2)
        if facts.is_pointer(name, linenum) and name in args:
            _report(error, filename, linenum, "sizeof-pointer",
                    f"'{name}' is a pointer, so sizeof({name}) in "
                    f"{m.group(1)}() is the pointer size, not the buffer "
                    "size.", 4)


def check_new_delete_mismatch(filename, clean_lines, linenum, error):
    line = clean_lines.elided[linenum]
    for m in re.finditer(rf"\bdelete\s*(\[\s*\])?\s*({_IDENT})\s*;", line):
        array_delete, name = bool(m.group(1)), m.group(2)
        allocated_array = _facts(clean_lines).last_alloc(name, linenum)
        if allocated_array is None or allocated_array == array_delete:
            continue
        if allocated_array:
            msg = f"'{name}' was allocated with new[] but freed with delete."
        else:
            msg = f"'{name}' was allocated with new but freed with delete[]."
        _report(error, filename, linenum, "new-delete-mismatch", msg, 4)


ALL_CHECKS = [
    check_assign_in_condition,
    check_empty_body,
    check_self_assign,
    check_self_compare,
    check_duplicate_operand,
    check_identical_branches,
    check_bitwise_precedence,
    check_not_precedence,
    check_loop_var_mismatch,
    check_unsigned_compare,
    check_size_minus_one,
    check_int_division,
    check_remove_without_erase,
    check_empty_instead_of_clear,
    check_unnamed_lock,
    check_catch_by_value,
    check_null_string,
    check_gets,
    check_strlen_no_terminator,
    check_sizeof_pointer,
    check_new_delete_mismatch,
]

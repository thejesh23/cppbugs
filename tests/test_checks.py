"""Every rule: code it must flag, and code it must leave alone.

The "clean" cases include real code from open-source projects that earlier
versions reported by mistake.
"""

import pytest

from cppbugs.engine import analyze_text
from cppbugs.rules import RULES


def rules_in(code, path="src/example.cc"):
    return {f.rule for f in analyze_text(path, code + "\n")}


def body(stmts):
    """Wraps statements in a function so they parse as code."""
    return "void f() {\n" + stmts + "\n}"


BUGGY = [
    ("assign-in-condition", body("if (x = 3) {}")),
    ("assign-in-condition", body("while (done = false) {}")),
    ("assign-in-condition", body("if (a.b = c) {}")),
    ("empty-body", body("if (x == 1);\n  { run(); }")),
    ("empty-body", body("for (int i = 0; i < n; ++i);\n  {\n    use(i);\n  }")),
    ("self-assign", body("x = x;")),
    ("self-assign", body("this->size_ = this->size_;")),
    ("self-compare", body("if (a < a) {}")),
    ("self-compare", body("if (count == count) {}")),
    ("duplicate-operand", body("if (ready && ready) {}")),
    ("duplicate-operand", body("if (v.size() || v.size()) {}")),
    ("identical-branches", body("int n = fast ? 1 : 1;")),
    ("bitwise-precedence", body("if (flags & MASK == 0) {}")),
    ("bitwise-precedence", body("if (x == y & 1) {}")),
    ("not-precedence", body("if (!count == 5) {}")),
    ("loop-var-mismatch", body(
        "for (int i = 0; i < n; ++i) {\n"
        "  for (int j = 0; i < m; ++j) {}\n}")),
    ("loop-var-mismatch", body(
        "for (int i = 0; i < n; ++i) {\n"
        "  for (int j = 0; j < m; ++i) {}\n}")),
    ("unsigned-compare", body("if (v.size() < 0) {}")),
    ("unsigned-compare", body("if (s.length() >= 0) {}")),
    ("size-minus-one", body("for (size_t i = 0; i < v.size() - 1; ++i) {}")),
    ("int-division", body("double half = 1 / 2;")),
    ("remove-without-erase", body("std::remove(v.begin(), v.end(), 0);")),
    ("remove-without-erase",
     body("std::remove_if(v.begin(), v.end(), pred);")),
    ("empty-instead-of-clear", body("items.empty();")),
    ("empty-instead-of-clear", body("p->names.empty();")),
    ("unnamed-lock", body("std::lock_guard<std::mutex>(mu);")),
    ("unnamed-lock", body("std::unique_lock<std::mutex>{mu};")),
    ("catch-by-value", body("try { run(); } catch (std::exception e) {}")),
    ("null-string", body("std::string s = NULL;")),
    ("gets", body("gets(buf);")),
    ("strlen-no-terminator", body("char* p = (char*)malloc(strlen(s));")),
    ("strlen-no-terminator", body("char* p = new char[strlen(s)];")),
    ("sizeof-pointer",
     "void f(char* buf) {\n  memset(buf, 0, sizeof(buf));\n}"),
    ("new-delete-mismatch", body("int* a = new int[10];\n  delete a;")),
    ("new-delete-mismatch", body("Foo* p = new Foo();\n  delete[] p;")),
    ("format-string", body("printf(message);")),
    ("unbounded-sprintf", body('sprintf(buf, "%s", name);')),
    ("unbounded-strcpy", body("strcpy(dst, src);")),
    ("memset-swapped-args", body("memset(buf, sizeof(buf), 0);")),
    ("pointer-increment", body("*count++;")),
    ("self-init-member",
     "class A {\n public:\n  explicit A(int x) : x_(x_) {}\n"
     "  int x_;\n};"),
    ("thread-unsafe-fn", body("char* t = strtok(s, \",\");")),
]


@pytest.mark.parametrize("rule,code", BUGGY)
def test_flags_bug(rule, code):
    assert rule in rules_in(code)


CLEAN = [
    # assign-in-condition
    ("assign-in-condition", body("if (x == 3) {}")),
    ("assign-in-condition", body("if ((x = next())) {}")),
    ("assign-in-condition", body("if (auto p = find(k)) {}")),
    ("assign-in-condition",
     body("if (const CharType* const end = encode(out, p)) {}")),
    ("assign-in-condition", body("while (p = q, q = next(q), p) {}")),
    ("assign-in-condition", body("while (line = read_line(f)) {}")),
    ("assign-in-condition", body("while (v = values[i++]) {}")),
    ("assign-in-condition", body("if (int n = count(); n > 0) {}")),
    ("assign-in-condition", body("if (a <= b) {}")),
    # empty-body
    ("empty-body", body("do {\n  step();\n} while (more());")),
    ("empty-body", body("while (*p++ == ' ');\nuse(p);")),
    ("empty-body", body("if (n == 0) ;\nelse if (n == 1) one();")),
    ("empty-body", "#define SKIP(x) \\\n  if ((x)) ;\n"),
    # self-assign / self-compare
    ("self-assign", body("x = y;")),
    ("self-assign", body("int dosec = sec;")),
    ("self-assign", body("volatile int x = 0;\n  x = x;")),
    ("self-compare", body("return value != value;  // NaN")),
    ("self-compare", "bool f(float fraction) {\n"
                     "  return fraction == fraction;\n}"),
    ("self-compare", body("assert(buckets[i] + stddevs[i] >= stddevs[i]);")),
    ("self-compare", body("std::array<std::array<char, 8>, 0x60> a;")),
    # duplicate-operand
    ("duplicate-operand", body("if (0x3134b <= cp && cp < 0x31350) {}")),
    ("duplicate-operand", body("if (rv && rv != NOT_FOUND) {}")),
    ("duplicate-operand", body("if (0xD800 > wc || wc >= 0xE000) {}")),
    ("duplicate-operand",
     body("ok = ('a' <= c && c <= 'z') || ('A' <= c && c <= 'Z');")),
    # identical-branches
    ("identical-branches", body("int n = fast ? 1 : 2;")),
    ("identical-branches", "#define E(x) ((x) ? NULL : NULL)\n"),
    # bitwise-precedence
    ("bitwise-precedence", body("if ((flags & MASK) == 0) {}")),
    ("bitwise-precedence", body("return &x == &object_;")),
    ("bitwise-precedence", body("if (*(ush*)&buf != 0) {}")),
    ("bitwise-precedence", body("if (a && b == c) {}")),
    # not-precedence
    ("not-precedence", body("if (!(count == 5)) {}")),
    ("not-precedence", body("return !operator==(other);")),
    ("not-precedence", body("if (!a == !b) {}")),
    ("not-precedence", body("ok = col + !incl <= kept;")),
    ("not-precedence", body("if (x != y) {}")),
    # loop-var-mismatch
    ("loop-var-mismatch", body("for (int i = 0, j = n; j >= 0; ++i, --j) {}")),
    ("loop-var-mismatch",
     body("for (n = 0; tags != NULL && tags[n] >= 0; n++) {}")),
    ("loop-var-mismatch", body("for (i = 1; group_count > 1; i++) {}")),
    ("loop-var-mismatch", body("for (nitems = i = 1; nitems <= i; i *= 2) {}")),
    ("loop-var-mismatch",
     body("for (auto it = j.begin(); it != j.end(); ++erased) {}")),
    # sizes
    ("unsigned-compare", body("if (v.size() > 0) {}")),
    ("size-minus-one", body("if (v.empty()) return;\n"
                            "for (size_t i = 0; i < v.size() - 1; ++i) {}")),
    ("size-minus-one", body("for (size_t i = 0; i + 1 < v.size(); ++i) {}")),
    ("int-division", body("double half = 1.0 / 2;")),
    ("int-division", body("double two = 4 / 2;")),
    # library misuse
    ("remove-without-erase",
     body("v.erase(std::remove(v.begin(), v.end(), 0), v.end());")),
    ("remove-without-erase", body('std::remove("old.txt");')),
    ("remove-without-erase", body('remove(path);')),
    ("empty-instead-of-clear", body("if (items.empty()) return;")),
    ("unnamed-lock", body("std::lock_guard<std::mutex> lock(mu);")),
    ("catch-by-value", body("try { run(); } catch (const std::exception& e) {}")),
    ("catch-by-value", body("try { run(); } catch (int code) {}")),
    ("null-string", body("std::string s;")),
    ("gets", body("fgets(buf, sizeof(buf), stdin);")),
    ("strlen-no-terminator", body("char* p = (char*)malloc(strlen(s) + 1);")),
    # sizeof-pointer
    ("sizeof-pointer", body("char buf[64];\n  memset(buf, 0, sizeof(buf));")),
    ("sizeof-pointer", "void f(Node* n) {\n"
                       "  memcpy(link, &n, sizeof(n));\n}"),
    ("sizeof-pointer", "void g(char* buf) {}\n"
                       "void f() {\n  uint8_t buf[256];\n"
                       "  fread(buf, 1, sizeof(buf), fp);\n}"),
    ("sizeof-pointer", "void g(const int64_t* scan) {}\n"
                       "void f() {\n  Hist scan;\n"
                       "  memset(scan, 0, sizeof(scan));\n}"),
    ("sizeof-pointer", body("int total = len * count;\n"
                            "  memset(count, 0, sizeof(count));")),
    # new/delete
    ("new-delete-mismatch", body("int* a = new int[10];\n  delete[] a;")),
    ("new-delete-mismatch",
     "void f() {\n  T* data = new T[n];\n  delete[] data;\n}\n"
     "void g(Data* data) {\n  delete data;\n}"),
    # engine rules
    ("format-string", body('printf("%s", message);')),
    ("format-string", body("printf(COLOR_RED);")),
    ("format-string", body('const char *const usage = "usage: x";\n'
                           "  printf(usage);")),
    ("unbounded-strcpy", body('strcpy(out, "...");')),
    ("unbounded-sprintf",
     "inline auto sprintf(string_view fmt) -> std::string;"),
]


@pytest.mark.parametrize("rule,code", CLEAN)
def test_leaves_clean_code_alone(rule, code):
    assert rule not in rules_in(code)


@pytest.mark.parametrize("rule", ["self-assign", "self-compare"])
def test_test_files_may_compare_with_themselves(rule):
    code = body("x = x;\n  CHECK(it < it);")
    assert rule in rules_in(code, "src/a.cc")
    assert rule not in rules_in(code, "tests/a_test.cc")


def test_numeric_sprintf_is_low():
    found = analyze_text("a.cc", body('sprintf(buf, "%d", n);'))
    assert [f.severity for f in found if f.rule == "unbounded-sprintf"] \
        == ["low"]


def test_nolint_by_cppbugs_rule_name():
    assert "self-assign" not in rules_in(
        body("x = x;  // NOLINT(cppbugs/self-assign)"))
    assert "format-string" not in rules_in(
        body("printf(msg);  // NOLINT(cppbugs/format-string)"))
    assert "self-assign" in rules_in(
        body("x = x;  // NOLINT(cppbugs/gets)"))


def test_style_problems_are_not_reported():
    code = "#include <stdio.h>\nusing namespace std;\nint f(int a,int b){" \
           "return a+b;}   \n"
    assert rules_in(code) <= {"missing-include"}  # low, off by default


def test_every_buggy_rule_exists():
    assert {r for r, _ in BUGGY} <= set(RULES)


def test_comments_and_strings_are_ignored():
    assert rules_in(body('// if (x = 3) {}\n  puts("x = x;");')) <= {"missing-include"}

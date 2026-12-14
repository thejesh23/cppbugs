"""The rules cppbugs reports, with severity, explanation and fix."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

SEVERITIES = ("low", "medium", "high")


def severity_rank(severity: str) -> int:
    return SEVERITIES.index(severity)


@dataclass(frozen=True)
class Rule:
    id: str
    title: str
    severity: str
    why: str
    fix: str


_RULES = [
    # Memory and buffers
    Rule("format-string", "Untrusted format string", "high",
         "A non-literal string is passed as the format to a printf-style "
         "function. Any % in it is read as a conversion, which can crash or "
         "leak memory.",
         'Pass the string as an argument: printf("%s", s).'),
    Rule("unbounded-sprintf", "sprintf can overflow its buffer", "medium",
         "sprintf writes as much as the format produces, with no limit, so "
         "long input overflows the destination.",
         "Use snprintf(buf, sizeof(buf), ...) or std::string formatting."),
    Rule("unbounded-strcpy", "strcpy/strcat can overflow its buffer", "medium",
         "strcpy and strcat copy until the source's terminator, whatever the "
         "size of the destination.",
         "Use snprintf, strlcpy where available, or std::string."),
    Rule("gets", "gets() always risks overflow", "high",
         "gets() cannot be told the buffer size; it was removed from C11 and "
         "C++14 for that reason.",
         "Use fgets(buf, sizeof(buf), stdin) or std::getline."),
    Rule("memset-swapped-args", "memset arguments swapped", "high",
         "memset(p, n, 0) writes zero bytes: the value and size arguments "
         "are in the wrong order.",
         "Write memset(p, 0, n)."),
    Rule("sizeof-pointer", "sizeof of a pointer used as a buffer size", "high",
         "sizeof(p) for a pointer is the pointer's size (4 or 8), not the "
         "size of what it points to, so the call touches too few bytes.",
         "Pass the real length, or sizeof(*p) times the element count."),
    Rule("strlen-no-terminator", "Buffer sized with strlen() has no room for "
         "the terminator", "high",
         "strlen() does not count the trailing '\\0', so a copy into this "
         "buffer writes one byte past its end.",
         "Allocate strlen(s) + 1 bytes."),
    Rule("new-delete-mismatch", "new[] freed with delete (or new with "
         "delete[])", "high",
         "Memory from new[] must be freed with delete[], and memory from "
         "new with delete. Mixing them is undefined behaviour.",
         "Match the forms, or use std::vector / std::unique_ptr<T[]>."),
    Rule("variable-length-array", "Variable-length array on the stack",
         "low",
         "The array size is only known at run time. VLAs are not standard "
         "C++ and a large size overflows the stack with no error.",
         "Use std::vector, or a compile-time constant size."),
    Rule("pointer-increment", "Pointer moved instead of the value", "high",
         "*p++ increments the pointer, not the value it points to; the "
         "dereference result is thrown away.",
         "Write (*p)++ or ++*p."),
    Rule("snprintf-size", "snprintf size is a number, not sizeof", "low",
         "A literal size can drift from the real buffer size when one of "
         "them changes.",
         "Pass sizeof(buf) as the size."),
    Rule("address-of-cast", "Address of a cast result", "low",
         "Taking the address of a cast's result usually points at a "
         "temporary, which is gone at the end of the statement.",
         "Cast the pointer instead: reinterpret_cast<T*>(&x)."),
    Rule("dangling-member-ref", "const reference member can dangle",
         "medium",
         "A class holding a const reference to a string keeps no copy; if it "
         "is built from a temporary, the member refers to freed memory.",
         "Store a value (std::string) or a std::string_view with care."),
    # Logic
    Rule("assign-in-condition", "Assignment used as a condition", "high",
         "A single = inside if/while assigns instead of comparing, so the "
         "branch depends on the assigned value.",
         "Use == to compare. If the assignment is meant, wrap it in extra "
         "parentheses: if ((x = f())) ..."),
    Rule("empty-body", "Stray semicolon makes the body empty", "high",
         "The ; right after the condition is the whole body. The block below "
         "runs unconditionally (if) or once after the loop (for/while).",
         "Remove the semicolon, or write {} if an empty body is meant."),
    Rule("self-assign", "Variable assigned to itself", "high",
         "x = x does nothing, which usually means the wrong name was typed "
         "on one side.",
         "Check which variable was meant, e.g. this->x = x."),
    Rule("self-compare", "Expression compared with itself", "high",
         "Comparing a value with itself always gives the same result.",
         "Check which variable was meant. For a NaN test use std::isnan."),
    Rule("duplicate-operand", "Same operand on both sides of && or ||",
         "medium",
         "a && a is just a; the second operand was probably meant to be "
         "something else.",
         "Check which condition was meant."),
    Rule("identical-branches", "Both branches of ?: are the same", "medium",
         "c ? a : a gives a whatever c is.",
         "Check which value was meant for one branch."),
    Rule("bitwise-precedence", "Bitwise operator mixed with == without "
         "parentheses", "high",
         "== binds tighter than &, | and ^, so flags & MASK == 0 means "
         "flags & (MASK == 0).",
         "Add parentheses: (flags & MASK) == 0."),
    Rule("not-precedence", "! applied before the comparison", "medium",
         "!a == b means (!a) == b, comparing a bool with b.",
         "Write !(a == b), or a != b."),
    Rule("loop-var-mismatch", "for loop tests or steps a different "
         "variable", "high",
         "The loop condition or step uses a different variable from the one "
         "the loop starts, typical of copy-pasted nested loops. The loop may "
         "never end or skip its body.",
         "Use the same variable in all three parts."),
    Rule("unsigned-compare", "Size compared with zero in a way that is "
         "always true or false", "medium",
         "size() is unsigned, so size() < 0 is always false and "
         "size() >= 0 is always true.",
         "Use empty(), or compare with the value that was meant."),
    Rule("size-minus-one", "size() - 1 wraps around when empty", "medium",
         "size() is unsigned; on an empty container size() - 1 is a huge "
         "number, so the loop reads out of bounds.",
         "Write i + 1 < v.size(), or check empty() first."),
    Rule("int-division", "Integer division assigned to a floating type",
         "medium",
         "Both operands are integers, so the division truncates before "
         "the result becomes floating point: 1 / 2 is 0.",
         "Make one operand floating: 1.0 / 2."),
    Rule("remove-without-erase", "std::remove result thrown away", "high",
         "std::remove/remove_if/unique only move elements; the container "
         "keeps its size until you erase the returned range.",
         "v.erase(std::remove(v.begin(), v.end(), x), v.end()), or "
         "std::erase(v, x) in C++20."),
    Rule("empty-instead-of-clear", "empty() called where clear() was meant",
         "high",
         "empty() only tests whether the container is empty; as a statement "
         "it does nothing.",
         "Call clear() to remove the elements."),
    Rule("self-init-member", "Member initialised with itself", "high",
         "x_(x_) reads the member before it has a value; the constructor "
         "parameter was probably meant.",
         "Initialise from the parameter: x_(x)."),
    Rule("unnamed-lock", "Lock guard destroyed at once", "high",
         "A lock_guard/unique_lock without a variable name is a temporary "
         "(or declares a new variable that shadows the mutex), so the mutex "
         "is not held for the code that follows.",
         "Give it a name: std::lock_guard<std::mutex> lock(m);"),
    Rule("catch-by-value", "Exception caught by value", "medium",
         "Catching a class by value copies it and slices derived exception "
         "types down to the base, losing their data and overrides.",
         "Catch by const reference: catch (const std::exception& e)."),
    Rule("null-string", "std::string built from a null pointer", "high",
         "Constructing std::string from NULL/0 dereferences a null pointer.",
         "Use an empty string: std::string s;"),
    Rule("thread-unsafe-fn", "Function that is not thread-safe", "low",
         "This function returns a pointer to shared static storage, so two "
         "threads calling it overwrite each other's result.",
         "Use the reentrant version named in the message."),
    # Portability and robustness
    Rule("implicit-conversion", "Single-argument constructor is not "
         "explicit", "low",
         "The compiler can call this constructor silently to convert a "
         "value, which can pick an unexpected overload.",
         "Mark the constructor explicit."),
    Rule("missing-include", "Standard header not included", "low",
         "The file uses a name from a header it does not include; it only "
         "builds because another header pulls it in, which can change.",
         "Include the header named in the message."),
    Rule("static-string", "Global std::string object", "low",
         "Global objects with constructors run in an unspecified order "
         "across files, so another global may use it before it exists.",
         "Use a constexpr char array or std::string_view."),
    Rule("printf-format", "Non-portable printf format", "low",
         "This conversion is not supported everywhere and can print garbage.",
         "Use standard conversions such as %lld."),
    Rule("make-pair-args", "make_pair with explicit template arguments",
         "low",
         "std::make_pair<A, B>(...) fails to compile, or binds wrongly, "
         "since C++11.",
         "Drop the template arguments, or use std::pair<A, B>(...)."),
]

RULES = {r.id: r for r in _RULES}

# Engine categories kept as bugs, each mapped to a rule. A category with
# several meanings is split by message text.
_ENGINE_MAP = [
    ("runtime/printf", r"Potential format string bug", "format-string"),
    ("runtime/printf", r"Never use sprintf", "unbounded-sprintf"),
    ("runtime/printf", r"snprintf is better than", "unbounded-strcpy"),
    ("runtime/printf", r"2nd arg to snprintf", "snprintf-size"),
    ("runtime/memset", r"", "memset-swapped-args"),
    ("runtime/init", r"", "self-init-member"),
    ("runtime/invalid_increment", r"", "pointer-increment"),
    ("runtime/threadsafe_fn", r"", "thread-unsafe-fn"),
    ("runtime/arrays", r"", "variable-length-array"),
    ("runtime/casting", r"address of a cast", "address-of-cast"),
    ("runtime/member_string_references", r"", "dangling-member-ref"),
    ("runtime/explicit", r"", "implicit-conversion"),
    ("build/include_what_you_use", r"", "missing-include"),
    ("runtime/string", r"", "static-string"),
    ("runtime/printf_format", r"", "printf-format"),
    ("build/explicit_make_pair", r"", "make-pair-args"),
]


def rule_for_engine(category: str, message: str) -> Optional[str]:
    """Maps an engine finding to a cppbugs rule id, or None to drop it."""
    for cat, pattern, rule_id in _ENGINE_MAP:
        if cat == category and re.search(pattern, message):
            return rule_id
    return None


ENGINE_CATEGORIES = sorted({c for c, _, _ in _ENGINE_MAP})

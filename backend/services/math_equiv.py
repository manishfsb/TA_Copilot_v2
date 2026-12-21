"""Free check of a student's final number against the rubric's final values.

The result is only a hint to the grader: under the instructor's rubric a correct
answer without documented method still scores 50, so a match never awards credit
on its own.

Steps:
1. Take the final answer: the last line of the student's LaTeX, then whatever
   follows the last "=", "≈" or "⇒".
2. Clean it: drop units and formatting, turn "%" into ÷100.
3. Turn it into a number: a plain literal directly, anything else through SymPy.
4. Compare it with each final value. A match on any one of them counts.

Two numbers match when they are within MAX_REL_DIFF of each other and one rounds
to the other at the other's number of significant figures. That accepts ordinary
rounding (11.89 vs 11.9, 0.0004 vs 0.00043) without accepting coarse guesses
(1 vs 1.4).
"""
import math
import re

from sympy import sympify
from sympy.parsing.latex import parse_latex

# Beyond this relative difference, two numbers never match, whatever the rounding.
MAX_REL_DIFF = 0.10

_RELATIONS = re.compile(
    r"(?<![<>!])=(?!=)|≈|≅|⇒|→|\\approx|\\simeq|\\cong|\\Rightarrow|\\implies|\\(?:long)?rightarrow|\\to(?![A-Za-z])")

# A plain number, optionally in scientific notation: 4.3, -0.5, 4.3e-4, 4.3 \times 10^{-4}
_LITERAL = re.compile(
    r"^(?P<mant>[+-]?(?:\d+\.?\d*|\.\d+))"
    r"(?:\s*(?:[eE]|(?:\*|×|·|\\times|\\cdot)\s*10\s*\^)\s*\{?\s*(?P<exp>[+-]?\d+)\s*\}?)?$")

# A trailing unit after a space, e.g. "13.3 inches", "0.5 kips", "2 m/s".
_TRAILING_UNIT = re.compile(r"^(?P<num>.*?[\d)\]}])\s+[A-Za-z][A-Za-z/.\s^²³0-9]*$")


def matches_final_value(student_latex: str, final_values: list) -> bool:
    """True if the student's final number matches any of the rubric's final values."""
    return check_final_values(student_latex, final_values)["matched"]


def check_final_values(student_latex: str, final_values: list) -> dict:
    """The numeric check with every intermediate step, for traces.

    Returns final_answer (the string taken from the student's work), student_value
    and student_sig_figs (None if it isn't a number), keys (each key value as parsed),
    matched, and matched_key (the first final value that matched, or None).
    """
    final = _final_answer(student_latex)
    student = _parse_number(final)
    details = {
        "final_answer": final,
        "student_value": student[0] if student else None,
        "student_sig_figs": student[1] if student else None,
        "keys": [],
        "matched": False,
        "matched_key": None,
    }
    for key in final_values:
        if isinstance(key, bool):
            continue
        expected = _parse_number(str(key))
        hit = student is not None and expected is not None and _numbers_match(student, expected)
        details["keys"].append({
            "key": key,
            "value": expected[0] if expected else None,
            "sig_figs": expected[1] if expected else None,
            "matched": hit,
        })
        if hit and not details["matched"]:
            details["matched"] = True
            details["matched_key"] = key
    return details


# A number written anywhere in the student's work: 1.50, .309, 3.33, 4.3e-4
_NUMBER_IN_TEXT = re.compile(r"(?<![\w.])(\d+\.\d+|\d+|\.\d+)(?:[eE][+-]?\d+)?(?![\w])")


def find_values_in_work(student_work: str, values: list) -> dict:
    """Which of the rubric's intermediate values appear anywhere in the student's work.

    Every number in the work is compared with each value using the same rounding
    rule as the final-answer check. Written numbers with fewer than 2 significant
    figures only count for values that have 1 themselves, since the work is full of
    small numbers (the "1" in "1 - 0.99953") that would otherwise match by rounding.
    A value may be a bare number (1.50) or a labelled step ("mu_X = 1.50"); the number
    after the last "=" is used. Steps with no number, or ending in 0, ("f_S'(s) = -s/144 + 1/24 = 0"
    ends in a number, "P(X <= 15) = 1 - (10/15)^4" does not) go to not_numeric and
    are left out of the share.
    Returns found, missing, not_numeric and the share found.
    """
    written = [p for p in (_parse_literal(m.group(0))
                           for m in _NUMBER_IN_TEXT.finditer(student_work or "")) if p]
    found, missing, not_numeric = [], [], []
    for value in values:
        if isinstance(value, bool):
            continue
        expected = _parse_number(_final_answer(str(value)))
        if expected is None or expected[0] == 0:  # a step ending in 0 says nothing
            not_numeric.append(value)
            continue
        min_sig = min(expected[1] or 2, 2)
        hit = any(_numbers_match(w, expected) for w in written if w[1] >= min_sig)
        (found if hit else missing).append(value)
    total = len(found) + len(missing)
    return {"found": found, "missing": missing, "not_numeric": not_numeric,
            "share_found": round(len(found) / total, 3) if total else None,
            "numbers_in_work": len(written)}


def _final_answer(text: str) -> str:
    """The part of the student's work that holds the final answer."""
    text = re.sub(r"\$+|\\\[|\\\]|\\\(|\\\)", " ", text or "")
    # A boxed answer keeps its content: \boxed{E(x)=13.33} → E(x)=13.33 (one level of nested braces)
    text = re.sub(r"\\boxed\s*\{([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}", r"\1", text)
    pieces = [p.strip() for p in re.split(r"\n|\\\\|;", text) if p.strip()]
    if not pieces:
        return ""
    # The last number on the last line: skip a trailing word ("= 5.469 = mean")
    sides = [_strip_unmatched(x.strip()) for x in _RELATIONS.split(pieces[-1])]
    for side in reversed(sides):
        if side and _parse_number(side) is not None:
            return side
    return sides[-1]


def _strip_unmatched(s: str) -> str:
    """Drop closing brackets left over from a split, e.g. "6]}" from \\text{[mean = 6]}."""
    while s and s[-1] in ")]}" and s.count(s[-1]) > s.count({")": "(", "]": "[", "}": "{"}[s[-1]]):
        s = s[:-1].rstrip()
    return s


def _parse_number(raw: str) -> tuple[float, int | None] | None:
    """(value, significant figures) for a written answer, or None if it isn't a number.

    Significant figures are None when the answer is an exact expression such as 12/3.
    """
    s = raw.strip()
    if not s:
        return None

    percent = "%" in s
    s = s.replace("\\%", "").replace("%", "")

    # Formatting wrappers keep their content; \text{...} is a unit or a word and goes.
    s = re.sub(r"\\(?:mathbf|boldsymbol|textbf|bm|boxed|mathrm)\s*\{([^{}]*)\}", r"\1", s)
    s = re.sub(r"\\text\s*\{[^{}]*\}", "", s)
    s = s.replace("\\,", "").replace("\\!", "").replace("\\ ", " ").replace("−", "-")
    s = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", s)  # thousands separators
    s = s.strip().rstrip(".").strip()

    unit = _TRAILING_UNIT.match(s)
    if unit:
        s = unit.group("num").strip()

    parsed = _parse_literal(s)
    if parsed is None:
        value = _evaluate(s)
        if value is None:
            return None
        parsed = (value, None)

    value, sig_figs = parsed
    if percent:
        value /= 100
    return value, sig_figs


def _parse_literal(s: str) -> tuple[float, int] | None:
    m = _LITERAL.match(s)
    if not m:
        return None
    mantissa = m.group("mant")
    exponent = int(m.group("exp")) if m.group("exp") else 0
    return float(mantissa) * 10 ** exponent, _sig_figs(mantissa)


def _sig_figs(mantissa: str) -> int:
    """Significant figures of a written number. Trailing zeros of an integer count."""
    digits = mantissa.lstrip("+-").replace(".", "").lstrip("0")
    return max(len(digits), 1)


def _evaluate(s: str) -> float | None:
    """Evaluate an expression such as 12/3, \\frac{12}{3} or (2/3)^4 to a number."""
    plain = s
    for _ in range(5):  # \frac{a}{b} → ((a)/(b)), innermost first
        plain = re.sub(r"\\[dt]?frac\s*\{([^{}]*)\}\s*\{([^{}]*)\}", r"((\1)/(\2))", plain)
    plain = re.sub(r"\\sqrt\s*\{([^{}]*)\}", r"sqrt(\1)", plain)
    plain = re.sub(r"\\(?:left|right)", "", plain)
    plain = (plain.replace("\\times", "*").replace("\\cdot", "*").replace("×", "*")
             .replace("·", "*").replace("÷", "/").replace("{", "(").replace("}", ")")
             .replace("^", "**"))

    candidates = [plain]
    if "\\" in s:
        candidates.append(s)  # leave anything the substitutions missed to the LaTeX parser

    for i, expr in enumerate(candidates):
        try:
            result = parse_latex(expr) if i == 1 else sympify(expr)
            if not result.is_number:
                continue
            value = complex(result.evalf())
        except Exception:  # SymPy raises many types on malformed input
            continue
        if value.imag == 0 and math.isfinite(value.real):
            return value.real
    return None


def _numbers_match(student: tuple[float, int | None], expected: tuple[float, int | None]) -> bool:
    a, a_sig = student
    b, b_sig = expected
    if a == b:
        return True
    if a == 0 or b == 0:
        return False
    rel_diff = abs(a - b) / max(abs(a), abs(b))
    if rel_diff <= 1e-9:
        return True
    if rel_diff > MAX_REL_DIFF:
        return False
    # Either side may be the rounded one.
    if a_sig is not None and math.isclose(_round_sig(b, a_sig), a, rel_tol=1e-9):
        return True
    if b_sig is not None and math.isclose(_round_sig(a, b_sig), b, rel_tol=1e-9):
        return True
    return False


def _round_sig(x: float, sig_figs: int) -> float:
    return round(x, sig_figs - 1 - math.floor(math.log10(abs(x))))


def extract_latex_expressions(text: str) -> list[str]:
    """Pull all LaTeX math expressions from a text string."""
    patterns = [
        r'\$\$(.+?)\$\$',   # display math
        r'\$(.+?)\$',        # inline math
        r'\\[(.+?)\\]',      # bracket notation
        r'\\((.+?)\\)',      # paren notation
    ]
    results = []
    for pattern in patterns:
        results.extend(re.findall(pattern, text, re.DOTALL))
    return [r.strip() for r in results]

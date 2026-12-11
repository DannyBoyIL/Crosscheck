"""Checking an answer against reference queries (ported from the capstone).

A plain check, not a judge: the answer passes if its first number (years and "Q2" skipped,
"forty-one" read as 41) equals a reference result; a Yes/No reference passes if the answer
starts with it. It can miss an answer that is right but phrased oddly - read the failures.
"""

import re

from crosscheck.sql import execute

UNITS = "zero one two three four five six seven eight nine ten eleven twelve thirteen".split()
UNITS += "fourteen fifteen sixteen seventeen eighteen nineteen".split()
TENS = {
    word: 10 * n for n, word in enumerate("_ _ twenty thirty forty fifty sixty seventy eighty ninety".split())
}
del TENS["_"]


def word_number(word):
    """'nine' -> 9, 'forty-one' -> 41, anything else -> None."""
    parts = word.lower().split("-")
    if len(parts) == 1:
        return UNITS.index(parts[0]) if parts[0] in UNITS else TENS.get(parts[0])
    if len(parts) == 2 and parts[0] in TENS and parts[1] in UNITS[1:10]:
        return TENS[parts[0]] + UNITS.index(parts[1])
    return None


def first_number(answer):
    tokens = re.findall(
        r"(?<![\w.])(\d+(?:\.\d+)?|[A-Za-z]+(?:-[A-Za-z]+)?)(?![\w.]?\d)", answer.replace(",", "")
    )
    for token in tokens:
        if word_number(token) is not None:
            return float(word_number(token))
        if re.fullmatch(r"\d+(\.\d+)?", token) and not re.fullmatch(r"20\d\d", token):
            return float(token)
    return None


def reference_values(queries):
    """The first cell of each reference query: all of them count as right."""
    values = []
    for sql in queries:
        value = execute(sql)[1][0][0]
        values.append(value if isinstance(value, str) else float(value))  # 'Yes'/'No' or a number
    return values


def is_right(answer, expected):
    if isinstance(expected[0], str):
        return answer.lower().startswith(expected[0].lower())
    number = first_number(answer)
    return number is not None and any(abs(number - value) < 0.01 for value in expected)

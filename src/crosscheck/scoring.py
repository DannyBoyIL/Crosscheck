"""Checking an answer against reference queries (ported from the capstone).

Plain checks, not a judge. They can miss an answer that is right but phrased oddly: read the failures.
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
    """The answer's first number, years skipped. Digits win over number words: in "tickets that
    have one ... 4.03", the answer is 4.03, not 1. Words count only when there are no digits
    ("forty-one tickets")."""
    text = answer.replace(",", "")
    for token in re.findall(r"(?<![\w.])\d+(?:\.\d+)?(?![\w.]?\d)", text):
        if not re.fullmatch(r"20\d\d", token):
            return float(token)
    for token in re.findall(r"[A-Za-z]+(?:-[A-Za-z]+)?", text):
        if word_number(token) is not None:
            return float(word_number(token))
    return None


def reference_values(queries):
    """The first cell of each reference query: all of them count as right."""
    values = []
    for sql in queries:
        value = execute(sql)[1][0][0]
        values.append(value if isinstance(value, str) else float(value))  # 'Yes'/'No' or a number
    return values


def is_right(answer, expected):
    """Numbers: the answer's first number equals any reference. Yes/No: the answer starts with it.
    Other text (a plan or a person): the answer contains it."""
    if isinstance(expected[0], str):
        if expected[0].lower() in ("yes", "no"):
            return answer.strip().lower().startswith(expected[0].lower())
        return any(value.lower() in answer.lower() for value in expected)
    number = first_number(answer)
    return number is not None and any(abs(number - value) < 0.01 for value in expected)


def has_facts(answer, facts):
    """Docs answers: every group of facts must appear, each group listing accepted spellings.
    Thousands separators are ignored, so "1,000" matches "1000"."""
    text = re.sub(r"(?<=\d),(?=\d)", "", answer.lower())
    return all(any(re.sub(r"(?<=\d),(?=\d)", "", fact.lower()) in text for fact in group) for group in facts)

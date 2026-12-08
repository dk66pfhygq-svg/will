"""Recognize integer and decimal Korean exam score labels."""

import re


NUMBER = r"\d+(?:\.\d+)?"
SCORE = re.compile(r"\[\s*(" + NUMBER + r")\s*점\s*\]")
SCORE_HEAD = re.compile(r"\[\s*(?:\d+(?:\.\d*)?\s*(?:점\s*)?)?$")
SCORE_TAIL = re.compile(r"^\s*(?:\.?\d+\s*)?(?:점\s*)?\]")


def score_value(number):
    return float(number) if "." in number else int(number)

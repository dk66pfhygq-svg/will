#!/usr/bin/env python3
"""Normalize Hancom equation scripts before measuring and laying out equation objects."""

import argparse
import json
import sys

from equation_boundaries import normalize_boundaries
from equation_parentheses import normalize_parentheses, parenthesis_edits
from equation_style import (
    normalize_absolute_values, normalize_composition, normalize_logarithms, normalize_parallel_relation,
    normalize_segment_scalar_style, normalize_terminal_by_spacing,
)
from statistics_spacing import terminal_x_spacings
from triangle_notation import normalize_triangle_symbol


def normalize_equation(script):
    """Apply the typographic conventions before measuring the equation."""
    script = normalize_boundaries(normalize_absolute_values(script))
    new_closings = {pair.closing for pair in parenthesis_edits(script)}
    if new_closings:
        # Retain the existing backtick and the visible clearance at a plain X.
        cushions = (site.closing_offset for site in terminal_x_spacings(script)
                    if site.conforms and site.closing_offset in new_closings)
        for position in sorted(cushions, reverse=True):
            script = script[:position] + ' " " ' + script[position:]
    script = normalize_composition(normalize_logarithms(normalize_parentheses(script)))
    script = normalize_segment_scalar_style(normalize_terminal_by_spacing(script))
    return normalize_triangle_symbol(normalize_parallel_relation(script))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--json', action='store_true', help='Read and write a JSON array of scripts')
    args = parser.parse_args()
    if args.json:
        try:
            scripts = json.load(sys.stdin)
        except ValueError as error:
            parser.error(str(error))
        if not isinstance(scripts, list) or any(not isinstance(script, str) for script in scripts):
            parser.error('수식 스크립트를 문자열 목록으로 지정하세요.')
        json.dump([normalize_equation(script) for script in scripts], sys.stdout, ensure_ascii=False)
        sys.stdout.write('\n')
    else:
        sys.stdout.write(normalize_equation(sys.stdin.read()))


if __name__ == '__main__':
    main()

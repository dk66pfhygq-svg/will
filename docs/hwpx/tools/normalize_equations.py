#!/usr/bin/env python3
"""Normalize Hancom equation scripts before measuring and laying out equation objects."""

import argparse
import json
import sys

from equation_parentheses import normalize_parentheses
from equation_style import normalize_logarithms


def normalize_equation(script):
    """Apply the parenthesis and logarithm conventions to one equation script."""
    return normalize_logarithms(normalize_parentheses(script))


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

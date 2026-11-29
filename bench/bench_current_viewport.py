"""The pre-Phase-6 Dear PyGui viewport baseline is historical.

Use ``npm run bench:viewport`` to measure the current web viewport.
"""
import sys


def main() -> int:
    print("The Dear PyGui renderer was retired in Phase 6; use "
          "npm run bench:viewport for current measurements.")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())

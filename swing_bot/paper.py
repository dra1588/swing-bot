"""Retired H1 paper entrypoint: intentionally fails before reading credentials.

H1 failed its preregistered development gates. A new approved hypothesis must
have a separate entrypoint and book; adding credentials cannot revive H1.
The legacy execution module remains available for offline regression tests.
"""
import sys

RETIRED_REASON = (
    "SWING_H1_RETIRED: H1 failed development gates; paper execution is disabled. "
    "H2 is also dropped; H3 needs a separately approved forward protocol and implementation. "
    "No credentials were read, data fetched, or orders submitted."
)


def main():
    sys.exit(RETIRED_REASON)


if __name__ == "__main__":
    main()

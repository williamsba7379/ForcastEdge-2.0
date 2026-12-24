"""CLI wrapper for ATS 3.9 grading: python -m ats39.grade ..."""
from .grading import main

if __name__ == "__main__":
    raise SystemExit(main())

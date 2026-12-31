"""Take the arm of the check that the command line names."""

import sys

import sample_arms

if sample_arms.pick(sys.argv[1] == "one") == (1 if sys.argv[1] == "one" else 2):
    print(f"ok arm {sys.argv[1]}")
else:
    print(f"not ok arm {sys.argv[1]}")

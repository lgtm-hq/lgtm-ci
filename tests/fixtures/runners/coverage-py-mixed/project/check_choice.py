"""Load the function, and call it when the command line says so."""

import sys

import sample_choice

if sys.argv[1] == "called" and sample_choice.choose(True) != 1:
    print("not ok called")
else:
    print(f"ok {sys.argv[1]}")

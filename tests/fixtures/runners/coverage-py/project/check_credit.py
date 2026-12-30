"""Run the three checks with a flag that is true and say how it went."""

import sample_credit

print("ok credit" if sample_credit.total(True) == 7 else "not ok credit")

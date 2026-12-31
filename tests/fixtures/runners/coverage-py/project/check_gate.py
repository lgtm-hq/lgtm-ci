"""Open the gate with a key, the only way the tests ever take."""

import sample_gate

if sample_gate.opened("a key") == "the hall, the vault":
    print("ok opens")
else:
    print("not ok opens")

"""The module's tests of the figures a fill draws, run on an organization that fills by its own action
(``test_sbir_fill_own.py``; #770)."""
from test_sbir_rw_fill import *  # noqa: F403
from test_sbir_fill_own import firm, kept_here, theirs  # noqa: F401 - in place of the module's fixture

for _name in [n for n in globals() if n.startswith("test_") and "figure" not in n]:
    del globals()[_name]
kept_here(globals())

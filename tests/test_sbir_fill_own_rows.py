"""The module's tests of the rows a fill adds to a table, run on an organization that fills by its own action
(``test_sbir_fill_own.py``; #770)."""
from test_sbir_rows import *  # noqa: F403
from test_sbir_fill_own import firm, kept_here, theirs  # noqa: F401 - in place of the module's fixture

kept_here(globals())

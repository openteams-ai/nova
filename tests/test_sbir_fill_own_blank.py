"""The module's tests of a document left blank, run on an organization that fills by its own action
(``test_sbir_fill_own.py``; #770)."""
from test_sbir_left_blank import *  # noqa: F403
from test_sbir_fill_own import firm, kept_here, theirs  # noqa: F401 - in place of the module's fixture

kept_here(globals())

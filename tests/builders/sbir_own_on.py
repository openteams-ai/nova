"""``pytest -p tests.builders.sbir_own_on``: the module's tests run on an organization that made the SBIR work its own
(``builders/sbir_own.py``). The same as ``NOVA_SBIR_OWN=1``, for a runner that passes no environment."""
import os

os.environ["NOVA_SBIR_OWN"] = "1"

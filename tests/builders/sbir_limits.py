"""Where the SBIR module writes a limit and asks nobody, and why it may (tests/test_limits_set_by.py keeps the list)."""

MAY_WRITE = {
    ("modules/sbir/lib/pages.py", "ensure_space"): "SBIR work is private: the module makes its own new space so, and never limits one that is there",
    ("modules/sbir/lib/upgrades.py", "_reach"): "an upgrade's: a group more on the limit of the module's own space",
}

"""Where the module's code asks about a type and not about a record, and why: its entries of the scan in tests/test_permissions_audit.py,
which reads them here."""

AT_LARGE = {
    "which types someone can search, list, filter or name: their records are found by the hub's own search, which asks about each": [
        ("modules/sbir/lib/month.py", "may"), ("modules/sbir/lib/screen.py", "may"), ("modules/sbir/lib/screen.py", "_no_limit")],
}

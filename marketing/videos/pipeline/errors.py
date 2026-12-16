"""The pipeline's own error, in a module with no imports so the directions check can use it without a browser."""


class Failed(RuntimeError):
    """The hub did not do what the scene shows: nothing is faked, the build stops."""

"""What Lattice answers when it can't do what was asked. The API turns them into 404 and 400."""


class NotFound(LookupError):
    """the thing asked for isn't there"""


class Invalid(ValueError):
    """what was sent doesn't make sense, or isn't allowed"""

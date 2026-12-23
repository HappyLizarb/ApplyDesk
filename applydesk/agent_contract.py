"""Bounded argument checks for tool calls and dialog answers; unknown fields are refused."""


def object_fields(value, required, optional=()):
    """Reject unknown fields so callers cannot smuggle status or confirmation writes."""
    if not isinstance(value, dict) or not set(required) <= set(value) <= set(required) | set(optional):
        raise ValueError("Expected fields: " + ", ".join(required))
    return value


def string(value, limit=10000, empty=False):
    """Bound plain-text payloads before they enter persistent records or rendered files."""
    if not isinstance(value, str) or len(value) > limit or (not empty and not value.strip()):
        raise ValueError("Expected nonempty bounded text.")
    return value.strip()

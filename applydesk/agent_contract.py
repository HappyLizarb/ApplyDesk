"""Bounded argument checks for tool calls and dialog answers; unknown fields are refused."""


def object_fields(value, required):
    """Reject missing or extra arguments at each input boundary."""
    if not isinstance(value, dict) or value.keys() != set(required):
        raise ValueError("Expected fields: " + ", ".join(required))


def string(value, limit=10000, empty=False):
    """Bound plain-text payloads before they enter persistent records or rendered files."""
    if not isinstance(value, str) or len(value) > limit or (not empty and not value.strip()):
        raise ValueError("Expected nonempty bounded text.")
    return value.strip()

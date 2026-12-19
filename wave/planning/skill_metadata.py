"""CCC orchestrator decision support."""

ALLOWED_TRIGGERS = ("implement", "repair", "tests", "context", "multi", "mapping", "navigation", "evidence", "specialist")
MAX_DESCRIPTION_LENGTH = 160


def _field_value(line, prefix):
    """Return the text after an exact prefix, or raise ValueError."""
    if not line.startswith(prefix):
        raise ValueError("expected line starting with " + repr(prefix))
    return line[len(prefix):]


def parse(header, folder):
    """Parse a three-line skill header into (description, triggers).

    Lines must be 'name: ', 'description: ' and 'triggers: ' in order.
    The name must equal folder. The reserved specialist trigger must stand
    alone. Raises ValueError on any violation.
    """
    lines = header.split(chr(10))
    if len(lines) != 3:
        raise ValueError("header must have exactly three lines")
    name = _field_value(lines[0], "name: ")
    description = _field_value(lines[1], "description: ")
    triggers_text = _field_value(lines[2], "triggers: ")

    if name != folder:
        raise ValueError("name must match folder")

    if (
        not description
        or description != description.strip()
        or not description.isprintable()
        or len(description) > MAX_DESCRIPTION_LENGTH
    ):
        raise ValueError("invalid description")

    triggers = triggers_text.split(" ")
    if any(trigger not in ALLOWED_TRIGGERS for trigger in triggers):
        raise ValueError("invalid trigger")
    if len(set(triggers)) != len(triggers):
        raise ValueError("duplicate trigger")
    if "specialist" in triggers and len(triggers) != 1:
        raise ValueError("specialist trigger must be used alone")

    return description, triggers

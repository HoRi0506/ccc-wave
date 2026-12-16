"""CCC orchestrator decision support."""


def labels(nodes, allowed):
    """Return a copy of each valid skill list, or an empty list."""
    result = []
    for node in nodes:
        skills = node.get("skills")
        if (
            type(skills) is list
            and len(skills) <= 3
            and all(type(skill) is str and skill in allowed for skill in skills)
            and len(set(skills)) == len(skills)
        ):
            result.append(skills.copy())
        else:
            result.append([])
    return result

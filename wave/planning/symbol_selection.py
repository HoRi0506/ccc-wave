"""CCC orchestrator decision support."""


def classify(candidates, semantic, lexical, limited):
    """Split candidate paths into semantic, lexical and manual-review lists.

    Advisory only; inputs are not mutated. Matches not in candidates are
    ignored. When limited is True, every non-semantic candidate is placed
    in the lexical list. Each list keeps candidate order.
    """
    semantic_set = set(semantic)
    lexical_set = set(lexical)
    semantic_matches = []
    lexical_matches = []
    manual_review = []
    for path in candidates:
        if path in semantic_set:
            semantic_matches.append(path)
        elif limited or path in lexical_set:
            lexical_matches.append(path)
        else:
            manual_review.append(path)
    return semantic_matches, lexical_matches, manual_review

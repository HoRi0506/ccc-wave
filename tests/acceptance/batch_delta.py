def delta(split, merged):
    """Return split-minus-merged differences when both results are correct and priced."""
    if split["correct"] is not True or merged["correct"] is not True:
        return None
    if split["cost"] is None or merged["cost"] is None:
        return None
    return (
        split["calls"] - merged["calls"],
        split["cost"] - merged["cost"],
        split["milliseconds"] - merged["milliseconds"],
    )

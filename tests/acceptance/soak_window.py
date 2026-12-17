def drift(rows, width):
    """Return per-metric maximum changes from the first to last window."""
    if type(width) is not int or width <= 0 or len(rows) < 2 * width:
        return None

    first_window = rows[:width]
    last_window = rows[-width:]
    return (
        max(rss for rss, storage in last_window)
        - max(rss for rss, storage in first_window),
        max(storage for rss, storage in last_window)
        - max(storage for rss, storage in first_window),
    )

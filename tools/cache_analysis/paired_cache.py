"""Compare offline paired costs in integer units of 1e-7 USD."""


def compare(rows):
    """Validate every pair and return totals without modifying the input."""
    if type(rows) is not list or not rows:
        raise ValueError("rows must be a nonempty list of cost tuples")

    fresh = 0
    fork = 0
    wins = 0
    for row in rows:
        if type(row) is not tuple or len(row) != 2:
            raise ValueError("each row must be a two-element tuple")
        fresh_cost, fork_cost = row
        if any(type(cost) is not int or cost < 0 for cost in row):
            raise ValueError("costs must be exact nonnegative integers")
        fresh += fresh_cost
        fork += fork_cost
        wins += int(fork_cost < fresh_cost)

    return {
        "pairs": len(rows),
        "fresh": fresh,
        "fork": fork,
        "saved": fresh - fork,
        "wins": wins,
    }

"""CCC orchestrator decision support."""


def drift(rows):
    """Return last-quarter minus first-quarter mean memory and storage bytes."""
    quarter_size = len(rows) // 4
    first_quarter = rows[:quarter_size]
    last_quarter = rows[-quarter_size:]
    return [
        sum(row[column] for row in last_quarter) / quarter_size
        - sum(row[column] for row in first_quarter) / quarter_size
        for column in range(2, 5)
    ]

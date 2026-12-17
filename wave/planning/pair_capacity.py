def pair_indices(sizes: list[int], limit: int) -> list[tuple[int, int]]:
    """Return the lexicographically smallest maximum matching of feasible pairs."""
    def search(remaining):
        if not remaining:
            return ()

        first = remaining[0]
        best = search(remaining[1:])
        for position in range(1, len(remaining)):
            second = remaining[position]
            if sizes[first] + sizes[second] > limit:
                continue

            rest = remaining[1:position] + remaining[position + 1:]
            # The smallest remaining index keeps each candidate sorted.
            candidate = ((first, second),) + search(rest)
            if len(candidate) > len(best) or (
                len(candidate) == len(best) and candidate < best
            ):
                best = candidate

        return best

    return list(search(tuple(range(len(sizes)))))

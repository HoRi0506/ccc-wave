"""CCC orchestrator decision support."""

PROVIDERS = ("codex", "claude")


def summarize(roles):
    """Count worker and reviewer providers across [worker, reviewer] pairs.

    Model and effort are ignored. The input is not mutated.
    Raises ValueError for an unknown provider or a same-provider pair.
    """
    workers = {provider: 0 for provider in PROVIDERS}
    reviewers = {provider: 0 for provider in PROVIDERS}
    for worker, reviewer in roles:
        worker_provider = worker["provider"]
        reviewer_provider = reviewer["provider"]
        for provider in (worker_provider, reviewer_provider):
            if provider not in PROVIDERS:
                raise ValueError("unknown provider: %r" % (provider,))
        if worker_provider == reviewer_provider:
            raise ValueError("worker and reviewer share provider: %r" % (worker_provider,))
        workers[worker_provider] += 1
        reviewers[reviewer_provider] += 1
    return {"workers": workers, "reviewers": reviewers}

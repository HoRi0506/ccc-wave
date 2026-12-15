"""Build review jobs from an already validated, merged research report."""


def review_jobs(report, sources, roles):
    """Return selected lanes in order, sharing input references read-only."""
    questions = report["questions"]
    limitations = report["limitations"]
    if len(questions) != len(roles) or len(limitations) != len(roles):
        raise ValueError("questions and limitations must match the role count")
    for lane_limitations in limitations:
        if not isinstance(lane_limitations, list) or not all(
            isinstance(item, str) for item in lane_limitations
        ):
            raise ValueError("each lane's limitations must be a list of strings")

    claims = report["claims"]
    review_ids = set(report["review_ids"])
    jobs = []
    for lane, role_pair in enumerate(roles, start=1):
        selected = [
            claim for claim in claims
            if claim["result"] == lane and claim["id"] in review_ids
        ]
        if selected:
            payload = {
                "selected": selected,
                "question": questions[lane - 1],
                "limitations": limitations[lane - 1],
                "context": claims,
                "conflicts": report["conflicts"],
                "evidence": sources,
            }
            jobs.append((lane, role_pair[1], payload))
    return jobs

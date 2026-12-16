"""CCC orchestrator decision support."""


def preview(status):
    """Return observed lane counts for a valid interrupted runner snapshot."""
    if type(status) is not dict:
        return None

    runner = status.get("runner")
    reason = status.get("reason")
    if type(runner) is not str or runner != "interrupted":
        return None
    if type(reason) is not str or reason != "runner_exit":
        return None
    if status.get("children_remaining") is not False:
        return None

    revision = status.get("revision")
    if type(revision) is not int or not 1 <= revision <= 255:
        return None

    lanes = status.get("lanes")
    if type(lanes) is not list or len(lanes) > 8:
        return None

    verified = 0
    for lane in lanes:
        if type(lane) is not dict:
            return None
        lane_status = lane.get("status")
        if type(lane_status) is not str or not lane_status:
            return None
        if lane_status == "verified":
            verified += 1

    return {"revision": revision, "lanes": len(lanes), "verified": verified}

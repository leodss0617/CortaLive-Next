"""Fail-closed checks for the authenticated Termux update safety gate."""


def api_status_is_idle(payload):
    if not isinstance(payload, dict):
        return False

    if set(payload) != {
        "jobs", "clips", "marks", "channels", "engine_online",
        "channel_detection", "total_clips", "max_streams",
        "active_captures", "render",
    }:
        return False

    captures = payload.get("active_captures")
    if type(captures) is not int or captures < 0 or captures != 0:
        return False

    render = payload.get("render")
    if not isinstance(render, dict):
        return False
    if set(render) != {"current", "queued", "manual_queued", "tasks"}:
        return False

    queued = render["queued"]
    manual_queued = render["manual_queued"]
    tasks = render["tasks"]
    if type(queued) is not int or type(manual_queued) is not int:
        return False
    if queued != 0 or manual_queued != 0 or not isinstance(tasks, list) or tasks:
        return False

    current = render["current"]
    if not isinstance(current, dict):
        return False
    if set(current) != {
        "kind", "task_id", "job_id", "progress", "note",
        "cancelable", "cancel_requested",
    }:
        return False

    return (
        current["kind"] is None
        and current["task_id"] is None
        and current["job_id"] is None
        and type(current["progress"]) is int
        and current["progress"] == 0
        and type(current["note"]) is str
        and current["note"] == ""
        and type(current["cancelable"]) is bool
        and current["cancelable"] is False
        and type(current["cancel_requested"]) is bool
        and current["cancel_requested"] is False
    )

"""CCC orchestrator decision support."""


def lift(body):
    """Lift a shared task question into body['question_for_all_tasks'].

    The question is lifted only when ``body`` is an exact dict that has no
    ``question_for_all_tasks`` key and whose ``tasks`` is an exact list of
    2 to 8 exact dicts. Every task must hold the same exact str question,
    at least 128 characters long and not blank. In that case a new shallow
    dict is returned, with the question removed from shallow copies of each
    task. Otherwise the original argument is returned unchanged. The input is
    never mutated, and key order is preserved.
    """
    if type(body) is not dict or "question_for_all_tasks" in body:
        return body
    tasks = body.get("tasks")
    if type(tasks) is not list or not 2 <= len(tasks) <= 8:
        return body
    common_question = None
    for task in tasks:
        if type(task) is not dict or "question" not in task:
            return body
        question = task["question"]
        if type(question) is not str:
            return body
        if common_question is None:
            if len(question) < 128 or not question.strip():
                return body
            common_question = question
        elif question != common_question:
            return body
    lifted_tasks = [
        {key: value for key, value in task.items() if key != "question"}
        for task in tasks
    ]
    lifted = dict(body)
    lifted["tasks"] = lifted_tasks
    lifted["question_for_all_tasks"] = common_question
    return lifted

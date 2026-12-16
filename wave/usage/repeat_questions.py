"""CCC orchestrator decision support."""


def _qualifies(body):
    """Return True when body has the exact shape compact may rewrite."""
    if type(body) is not dict:
        return False
    if "question_for_all_tasks" in body or "question_definitions" in body:
        return False
    tasks = body.get("tasks")
    if type(tasks) is not list or not 3 <= len(tasks) <= 8:
        return False
    for task in tasks:
        if type(task) is not dict or "question_ref" in task:
            return False
        question = task.get("question")
        if type(question) is not str or not question.strip():
            return False
    return True


def _replace_question(task, ref):
    """Return a copy of task with question swapped for question_ref in place."""
    copied = {}
    for key, value in task.items():
        if key == "question":
            copied["question_ref"] = ref
        else:
            copied[key] = value
    return copied


def compact(body):
    """Pure final-review prompt helper that deduplicates long repeated questions.

    Each distinct question of at least 128 characters that occurs two or more
    times is moved into a new top-level question_definitions list (first
    occurrence order) and referenced from tasks by zero-based question_ref.
    Returns the original object when the shape does not qualify, when all
    questions are identical, or when no question qualifies. Never mutates.
    """
    if not _qualifies(body):
        return body
    questions = [task["question"] for task in body["tasks"]]
    if len(set(questions)) == 1:
        return body
    counts = {}
    for question in questions:
        counts[question] = counts.get(question, 0) + 1
    refs = {}
    definitions = []
    for question in questions:
        if question not in refs and len(question) >= 128 and counts[question] >= 2:
            refs[question] = len(definitions)
            definitions.append(question)
    if not definitions:
        return body
    new_tasks = []
    for task in body["tasks"]:
        question = task["question"]
        if question in refs:
            new_tasks.append(_replace_question(task, refs[question]))
        else:
            new_tasks.append(dict(task))
    result = dict(body)
    result["tasks"] = new_tasks
    result["question_definitions"] = definitions
    return result

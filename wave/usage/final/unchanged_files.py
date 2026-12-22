"""Lossless line references for changed files in checked final review packets."""
import json


NOTE = (
    'input.file_edits replaces entries omitted from input.files. For each path, '
    'concatenate the first prefix_lines original lines, replacement_text, and the '
    'last suffix_lines original lines (0 means none), using '
    'input.originals[path].splitlines(keepends=True). removed_text is the exact '
    'old middle. Review all changes in input.files and input.file_edits; compare '
    'both explicit middles.')


def _wire(value):
    return json.dumps(value, separators=(',', ':'), ensure_ascii=False,
                      allow_nan=False).encode('utf-8')


def _plain_files(value):
    return type(value) is dict and all(
        type(path) is str and bool(path) and type(text) is str
        for path, text in value.items())


def _valid(body):
    if type(body) is not dict:
        return False
    if type(body.get('checks')) is not str or body['checks'] != 'passed':
        return False
    if not _plain_files(body.get('originals')) or not body['originals']:
        return False
    if not _plain_files(body.get('files')):
        return False
    tasks = body.get('tasks')
    return (type(tasks) is list and bool(tasks)
            and all(type(task) is dict
                    and type(task.get('files')) is list and bool(task['files'])
                    and all(type(path) is str and bool(path) for path in task['files'])
                    for task in tasks))


def _edit(old, new):
    if len(old) < 1024 or old == new:
        return None
    before = old.splitlines(keepends=True)
    after = new.splitlines(keepends=True)
    prefix = 0
    while prefix < min(len(before), len(after)) and before[prefix] == after[prefix]:
        prefix += 1
    suffix = 0
    while (suffix < min(len(before), len(after)) - prefix
           and before[-suffix - 1] == after[-suffix - 1]):
        suffix += 1
    old_end = len(before) - suffix
    new_end = len(after) - suffix
    shared = sum(map(len, before[:prefix])) + sum(map(len, before[old_end:]))
    if shared < 512:
        return None
    return {'prefix_lines': prefix,
            'removed_text': ''.join(before[prefix:old_end]),
            'replacement_text': ''.join(after[prefix:new_end]),
            'suffix_lines': suffix}


def compact(envelope, source, *, final_lane, review_provider):
    """Return the original envelope unless complete UTF-8 transport gets smaller.

    Validate source before canonicalization can erase malformed container types.
    Validate the finished input too, preserving every earlier transport decision.
    References use only whole, nonoverlapping original lines; both middles remain
    explicit. Neither the source packet nor the envelope is mutated.
    """
    if (review_provider not in ('codex', 'claude')
            or type(final_lane) is not int or type(envelope) is not dict):
        return envelope
    body = envelope.get('input')
    if not _valid(source) or not _valid(body):
        return envelope
    if not 1 <= final_lane <= len(source['tasks']):
        return envelope
    reserved = ('file_edits', 'file_edits_note', 'original_copy_of')
    if any(key in value for value in (source, body, envelope) for key in reserved):
        return envelope
    files = dict(body['files'])
    edits = {}
    for path, new in body['files'].items():
        if path not in body['originals']:
            continue
        edit = _edit(body['originals'][path], new)
        # Exclude individually growing entries so one deletion cannot erase
        # savings from other files. The final comparison includes all overhead.
        if edit is not None and len(_wire({path: edit})) < len(_wire({path: new})):
            del files[path]
            edits[path] = edit
    if not edits:
        return envelope
    proposed = dict(envelope, input=dict(body, files=files, file_edits=edits))
    proposed['file_edits_note'] = NOTE
    return proposed if len(_wire(proposed)) < len(_wire(envelope)) else envelope

"""Small built-in advice cards. No filesystem discovery or tool permissions."""
from plan import digest, require, text
from skill_match import match

CATALOG = {
    'implementation': ('Keep changes focused and preserve existing invariants.', ['implement']),
    'context-selector': ('Trace dependencies within supplied context.', ['context']),
    'systematic-debugging': ('Trace evidence to the failing boundary.', ['repair']),
    'test-design': ('Cover observable behavior and regressions.', ['tests']),
    'interface-change': ('Protect callers across module boundaries.', ['multi']),
}


def details(key):
    if key == 'implementation':
        return 'Respect existing ownership and invariants. Keep unrelated files and behavior unchanged.'
    if key == 'context-selector':
        return 'Use supplied references to trace relevant callers. Treat missing context as unknown.'
    if key == 'systematic-debugging':
        return 'Trace the failure to its earliest supported cause. Address that cause and preserve unrelated behavior.'
    if key == 'test-design':
        return 'Cover normal and boundary inputs with deterministic assertions. Do not weaken existing checks.'
    if key == 'interface-change':
        return 'Check signatures and callers across supplied modules. Preserve compatibility unless explicitly changed.'
    raise ValueError('unknown internal skill')


def bind(task, node, executable):
    if 'skills' not in task:
        return
    keys = task['skills']
    if keys == 'auto':
        signals = [task['kind']]
        if task.get('context'):
            signals.append('context')
        if len(task['files']) > 1:
            signals.append('multi')
        keys = match({k:v[1] for k,v in CATALOG.items()}, signals)
    require(isinstance(keys, list) and len(keys) <= 3
            and all(isinstance(k, str) and k in CATALOG for k in keys)
            and len(keys) == len(set(keys)), 'invalid internal skills')
    cards = {k:details(k) for k in keys}
    node['skills'] = list(cards)
    node['skill_digest'] = digest(cards)
    if cards:
        question = text(executable['question'])
        guidance = ' '.join(f'[{k}] {v}' for k,v in cards.items())
        executable['question'] = text(question+' Internal guidance within existing scope: '+guidance)

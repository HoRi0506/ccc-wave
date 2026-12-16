"""Build public entry points separately from internal skills."""
import re
import runpy


def overlay(items, root):
    public = 'payload/.agents/skills/'
    scope = (root/'ccc/scope.md').read_text().rstrip()
    for name in ('ccc', 'csetup', 'cready', 'crdy', 'cgo', 'cclose'):
        source = root/name/'SKILL.md'
        if source.is_symlink() or source.parent.is_symlink():
            raise ValueError('linked entry point')
        data = source.read_text().replace('{{CCC_SCOPE}}', scope)
        if not data.startswith('---\nname: '+name+'\n'):
            raise ValueError('invalid entry point: '+name)
        items[public+name+'/SKILL.md'] = data.encode(), 0o600
    for name in ('ccc/portable.md', 'github/SKILL.md'):
        key = 'ccc/github/SKILL.md' if name.startswith('github/') else name
        items[public+key] = (root/name).read_bytes(), 0o600

    internal = 'payload/scripts/wave/skills/'
    for key in list(items):
        if key.startswith(internal):
            del items[key]
    parse = runpy.run_path(str(root.parent/'planning/skill_metadata.py'))['parse']
    agents = root/'agents'
    if agents.is_symlink():
        raise ValueError('linked skill root')
    for directory in sorted(agents.iterdir()):
        if directory.name.startswith('.'):
            continue
        source = directory/'SKILL.md'
        if (not re.fullmatch('[a-z][a-z0-9-]{0,47}', directory.name)
                or directory.is_symlink() or source.is_symlink() or not source.is_file()
                or source.stat().st_size > 8192):
            raise ValueError('invalid skill directory: '+directory.name)
        data = source.read_bytes()
        header, separator, body = data.decode().partition('\n---\n')
        if not header.startswith('---\n') or not separator:
            raise ValueError('invalid skill header')
        parse(header[4:], directory.name)
        guidance = ' '.join(body.split())
        if not guidance.isprintable() or not 1 <= len(guidance) <= 900:
            raise ValueError('invalid skill guidance: '+directory.name)
        items[internal+directory.name+'/SKILL.md'] = data, 0o600

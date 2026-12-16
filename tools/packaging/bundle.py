"""Refresh the portable skill overlay without rebuilding the sealed Rust preview."""
import argparse
import hashlib
import tempfile
import os
import json
from pathlib import Path
import tarfile

ROOT = Path(__file__).resolve().parents[2]
ARCHIVE = ROOT / 'runtime/runtime.tar.gz'
SKILLS = 'payload/.agents/skills/'
GUIDE = '$HOME/Library/Application Support/CCC/wave/current/.agents/skills/ccc/portable.md'
ROUTE = f"""
## 0.0.13 우선 분기
조사·비교·분석, Rust 전용 통합 조건 밖의 개발, Python, C, C++, Java, JS/TS, Go, 혼합 프로젝트와 LSP 탐색은 아래 파일을 먼저 읽고 해당 스킬의 wave 절차만 수행한다.
`{GUIDE}`
조사에는 프로젝트 초기화가 필요 없다. 새 경로의 계획, 실행 및 설정에는 아래의 Rust 전용 절차를 적용하지 않는다. 같은 요청을 중복 실행하지 않는다. 단일 무의존 Rust 라이브러리 변경은 아래 절차를 유지한다.

"""
HOOK = """    if arguments[:1] == ['wave']:
        sys.path.insert(0, str(Path(__file__).resolve().parent / 'wave'))
        import controller
        return controller.main(arguments[1:])
"""


def contents(dashboard=None):
    with tarfile.open(ARCHIVE) as archive:
        items = {f.name: (archive.extractfile(f).read(), f.mode) for f in archive if f.isfile()}
    key = 'payload/scripts/odyssey_host.py'
    body, mode = items[key]
    stream = b"""def image_digest(exe):
    h = hashlib.sha256()
    with exe.open('rb') as f:
        for chunk in iter(lambda: f.read(1048576), b''):
            h.update(chunk)
    return h.hexdigest()


"""
    if stream not in body:
        if body.count(b'digest(exe.read_bytes())') != 1 or body.count(b'def pinned_image(') != 1:
            raise ValueError('unexpected image validation boundary')
        body = body.replace(b'def pinned_image(', stream + b'def pinned_image(')
        items[key] = body.replace(b'digest(exe.read_bytes())', b'image_digest(exe)'), mode
    key = 'payload/examples/managed_repair/transport.py'
    body, mode = items[key]
    if b'child_watch' not in body:
        needle = b'    with subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.PIPE,'
        assert body.count(needle)==1
        body = body.replace(needle,b"""    import sys
    launch = getattr(sys.modules.get('child_watch'), 'launch', subprocess.Popen)
    with launch(argv, cwd=cwd, env=env, stdin=subprocess.PIPE,""")
        items[key] = body, mode
    body, mode = items[key]
    boundary = b"                            if data:\n                                continue"
    sent = b"""
                            observer = __import__('sys').modules.get('child_watch')
                            if observer is not None:
                                observer.sent()"""
    if sent not in body:
        if body.count(boundary) != 1:
            raise ValueError('unexpected stdin boundary')
        items[key] = body.replace(boundary, boundary + sent), mode
    body, mode = items[key]
    stdout = b"                                    output.extend(chunk)"
    observe = b"""                                    if not output:
                                        monitor = __import__('sys').modules.get('run_resources')
                                        if monitor is not None:
                                            monitor.sample()
"""
    if observe not in body:
        if body.count(stdout) != 1:
            raise ValueError('unexpected stdout boundary')
        items[key] = body.replace(stdout, observe + stdout), mode
    # Decode only the final answer after the existing envelope and session checks.
    # Other bundled entry points do not load the wave context.
    for name, expression in (
        (key, b"messages[0]"),
        ("payload/scripts/cgo_peer.py", b"event['result']"),
    ):
        body, mode = items[name]
        before = b"decode(" + expression + b")"
        after = (b"getattr(__import__('sys').modules.get('answer_format'), "
                 b"'decode_answer', lambda fn, text: fn(text))(decode, " + expression + b")")
        if after not in body:
            if body.count(before) != 1:
                raise ValueError('unexpected provider answer boundary: ' + name)
            items[name] = body.replace(before, after), mode
    key = 'payload/scripts/cgo_usage.py'
    body, mode = items[key]
    needle = b"        call['usage'] = {key: counts.get(key) for key in _COUNTERS}"
    hook = b"""
        pricing = sys.modules.get('agent_cost')
        if pricing is not None:
            pricing.extend(provider, raw, call['usage'])"""
    if hook not in body:
        if body.count(needle) != 1:
            raise ValueError('unexpected usage boundary')
        items[key] = body.replace(needle, needle + hook), mode
    # Removed source modules and role cards must not survive via the seed archive.
    prefix = 'payload/scripts/wave/'
    for key in list(items):
        if key.startswith(prefix) and key.endswith(('.py', '.md')):
            del items[key]
    from layout import modules
    for path in modules(ROOT/'wave'):
        items['payload/scripts/wave/'+path.name] = path.read_bytes(), 0o600
    for path in (ROOT/'wave/planning/roles').glob('*.md'):
        if path.name.startswith('._'):
            continue
        items['payload/scripts/wave/roles/'+path.name] = path.read_bytes(), 0o600
    github = 'github/SKILL.md'
    items[SKILLS+'ccc/'+github] = (ROOT/'wave/skills'/github).read_bytes(), 0o600
    items[SKILLS+'ccc/portable.md'] = (ROOT/'wave/skills/portable.md').read_bytes(), 0o600
    for name in ('ccc','csetup','cready','crdy','cgo'):
        key = SKILLS+name+'/SKILL.md'
        meta, body = items[key][0].decode().split('\n---\n',1)
        if name == 'ccc':
            meta = '---\nname: ccc\ndescription: CCC Wave. Explicit research, comparison or multi-language development with Codex and Claude.'
        for old in ('0.0.7', '0.0.8', '0.0.9', '0.0.10', '0.0.11', '0.0.12'):
            body = body.replace('## '+old+' 우선 분기', '## 0.0.13 우선 분기')
        if '## 0.0.13 우선 분기' not in body:
            body = ROUTE+body
        marker = '## 0.0.13 우선 분기'
        start = body.index(marker)+len(marker)
        if body[start:].startswith('\n## 세션별 하위 폴더'):
            end = body.index('\n조사·비교·분석,',start)
            body = body[:start]+body[end:]
        body = body[:start]+'\n'+(ROOT/'wave/skills/scope.md').read_text().rstrip()+body[start:]
        items[key] = (meta+'\n---\n'+body).encode(), 0o600
    items[SKILLS+'cclose/SKILL.md'] = (ROOT/'wave/skills/close.md').read_bytes(), 0o600
    key = SKILLS+'csetup/SKILL.md'
    data = items[key][0].decode()
    header, body = data.split('\n---\n',1)
    body = body.replace('## 0.0.10 우선 분기', '## 0.0.13 우선 분기')
    body = body.replace('## 0.0.12 우선 분기', '## 0.0.13 우선 분기')
    body = body[body.index('## 0.0.13 우선 분기'):]
    data = header+'\n---\n'+(ROOT/'wave/skills/setup.md').read_text()+'\n'+body
    items[key] = data.encode(), 0o600
    key = SKILLS+'ccc/agents/openai.yaml'
    items[key] = items[key][0].replace(b'Plan, cross-review and execute a Rust task',
                                     b'Research and review multilingual code'), 0o600
    key = 'payload/scripts/ccc_preview.py'
    script = items[key][0].decode()
    where = '    arguments = sys.argv[1:]\n'
    if HOOK not in script:
        assert script.count(where) == 1
        script = script.replace(where, where+HOOK)
    start = script.index(where)+len(where)
    end = script.index(HOOK, start)
    script = script[:start]+'''    sys.path.insert(0, str(Path(__file__).resolve().parent / 'wave'))
    import session_scope
    if os.environ.get('CODEX_THREAD_ID'):
        os.environ['CCC_SESSION_ID'] = os.environ['CODEX_THREAD_ID']
    if arguments[:2] == ['csetup', 'storage']:
        import storage_settings
        return storage_settings.main(arguments[2:])
    if arguments in (['cclose'], ['csetup', 'sessions']):
        import session_control
        return session_control.main(existing_viewer(resume=True), arguments == ['cclose'])
    if arguments[:1] in (['ccc'],['cgo'],['cready'],['crdy']):
        from public_labels import captions
        supplied = os.environ.get('CCC_PUBLIC_TITLES','')
        os.environ['CCC_PUBLIC_TITLES'] = '|'.join(captions(supplied,parallel=True))
    if arguments == ['csetup']:
        arguments += ['tools', os.getcwd()]
    tools = ('tools', 'install-tools', 'verify-tools', 'select', 'scope', 'clear-scope')
    if len(arguments)>1 and arguments[0]=='csetup' and arguments[1] in tools:
        import tool_setup
        status = tool_setup.main(arguments[1:])
        if status == 0 and arguments[1] in ('select','tools'):
            announce(existing_viewer())
        return status
    try:
        session_scope.guard_legacy(arguments)
    except (ValueError, OSError) as exc:
        print('anchor: check csetup scope before using legacy commands', file=sys.stderr)
        return 2
''' + script[end:]
    if 'def announce(viewer):' not in script:
        helper = """def announce(viewer):
    if viewer and 'CCC_LIVE_SOCKET' not in os.environ and os.getenv('CCC_LIVE_DEMO') != '1':
        import presence
        presence.register(viewer[1])


"""
        assert script.count('        print(viewer[0])') == 1
        script = script.replace('def existing_viewer(', helper+'def existing_viewer(')
        script = script.replace('        print(viewer[0])','        announce(viewer)\n        print(viewer[0])')
    if 'pending_delivery.resume(viewer)' not in script:
        assert script.count('        announce(viewer)\n') == 1
        script = script.replace('        announce(viewer)\n', """        announce(viewer)
        try:
            import pending_delivery
            pending_delivery.resume(viewer)
        except (OSError, ValueError):
            print('Dashboard sync unavailable.', file=sys.stderr)
""")
    import setup_overlay
    items[key] = setup_overlay.protect_entry(setup_overlay.apply(items, script)).encode(), 0o600
    manager = items['manage.py'][0].replace(b'ccc-wave 0.0.11', b'ccc-wave 0.0.13')
    manager = manager.replace(b"'crdy', 'cgo')", b"'crdy', 'cgo', 'cclose')")
    hook = b"    if previous and previous != dest and previous != current:"
    if b'viewer_upgrade.py' not in manager:
        assert manager.count(hook) == 1
        manager = manager.replace(hook, b"""    if current and args.action == 'install':
        subprocess.run([sys.executable, '-EsB', dest/'scripts/wave/viewer_upgrade.py'])
""" + hook)
    assert b"'cclose'" in manager
    manager = manager.replace(b'ccc-wave 0.0.12', b'ccc-wave 0.0.13')
    manager = setup_overlay.protect_manager(setup_overlay.defaults(manager))
    items['manage.py'] = manager, 0o600
    items['manage.py'] = items['manage.py'][0].replace(
        b'open a Rust project and invoke $csetup.', b'use $ccc for research or $csetup in a project.'), 0o600
    dashboard = dashboard or os.environ.get('CCC_DASHBOARD_ARTIFACT')
    if dashboard:
        items['payload/target/ccc-shared/ccc_dashboard'] = Path(dashboard).read_bytes(), 0o700
    if engine := os.environ.get('CCC_ENGINE_ARTIFACT'):
        items['payload/target/ccc-build/debug/ccc-orchestrator'] = Path(engine).read_bytes(), 0o700
    manifest = {k[8:]: hashlib.sha256(b).hexdigest()
                for k,(b,_) in items.items() if k.startswith('payload/')}
    items['manifest.json'] = json.dumps(manifest, sort_keys=True).encode(), 0o600
    return items


def build(dashboard=None):
    from archive_bytes import encode
    from check_payload import archive_files
    dashboard = dashboard or os.environ.get('CCC_DASHBOARD_ARTIFACT')
    if not dashboard or not Path(dashboard).is_file() or not Path(dashboard).stat().st_size:
        raise ValueError('provide a built dashboard via --dashboard or CCC_DASHBOARD_ARTIFACT')
    items = contents(dashboard)
    raw = encode(items)
    with tempfile.TemporaryDirectory(dir=ARCHIVE.parent) as directory:
        candidate = Path(directory) / ARCHIVE.name
        candidate.write_bytes(raw)
        expected = json.loads(contents(dashboard)['manifest.json'][0])
        if archive_files(candidate) != expected:
            raise ValueError('source changed during packaging')
        with tarfile.open(candidate) as packed:
            members = list(packed)
            if len(members) != len(items) or set(packed.getnames()) != set(items):
                raise ValueError('unexpected package entries')
            for entry in members:
                body, mode = items[entry.name]
                if not entry.isfile() or entry.mode != mode or packed.extractfile(entry).read() != body:
                    raise ValueError('package verification failed')
        if ARCHIVE.read_bytes() != raw:
            os.replace(candidate, ARCHIVE)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dashboard', type=Path)
    build(parser.parse_args().dashboard)

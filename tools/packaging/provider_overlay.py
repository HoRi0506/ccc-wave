"""Extend the embedded CLI adapter without persisting provider diagnostics."""

import claude_profile


def apply(items):
    def patch(name, before, after, count=1):
        key = 'payload/'+name+'.py'
        data, mode = items[key]
        if data.count(after) == count:
            return
        if data.count(before) != count:
            raise ValueError('unexpected adapter: '+name)
        items[key] = data.replace(before, after), mode

    peer = 'scripts/cgo_peer'
    patch(peer, b'model == WORKER', b"model in (WORKER, 'gpt-6.2-sol')", 3)
    patch(peer, b'    from cgo_usage import observe\n', b"""    monitor = __import__('sys').modules.get('failure_signal')
    if monitor:
        monitor.check(raw)
    from cgo_usage import observe
""")
    for name, suffix in [('cgo_usage', b', REVIEWER'), ('ccc_diagnostics', b",'claude-opus-5-5'")]:
        patch('scripts/'+name, b"'gpt-6.1-sol'"+suffix, b"'gpt-6.1-sol','gpt-6.2-sol'"+suffix)
    patch('scripts/cgo_live', b"'gpt-6.1-sol': 'sol'", b"'gpt-6.1-sol': 'sol', 'gpt-6.2-sol': 'sol'")
    patch('scripts/perf_observe',
          b' if total is not None and hit is not None and hit > total:',
          b" if total is not None and hit is not None and ("
          b"(getattr(__import__('sys').modules.get('agent_cost'), 'normalized_input', None)"
          b" or (lambda provider, total, hit: None if hit > total else total))"
          b"('codex', total, hit) is None):")
    patch('scripts/perf_observe',
          b' return dict(input=sum(parts) if None not in parts else None,',
          b" return dict(input=(getattr(__import__('sys').modules.get('agent_cost'),"
          b" 'normalized_input', None) or (lambda provider, *parts:"
          b" sum(parts) if None not in parts else None))('claude', *parts),")
    transport = 'examples/managed_repair/transport'
    patch(transport, b'    output = bytearray()', b'    output = bytearray()\n    diagnostic = bytearray()')
    patch(transport, b'                    require(status == 0,', b"""                    monitor = __import__('sys').modules.get('failure_signal')
                    if status and monitor:
                        monitor.check(bytes(output))
                        label = monitor.classify(diagnostic.decode(errors='replace'))
                        if label:
                            raise ValueError(label)
                    require(status == 0,""")
    patch(transport, b'                                    output.extend(chunk)', b"""                                    output.extend(chunk)
                                else:
                                    diagnostic.extend(chunk)
                                    del diagnostic[:-4096]""")
    patch(transport, b'                    except BlockingIOError:', b"""                    except BrokenPipeError:
                        if pipe is not proc.stdin:
                            raise
                    except BlockingIOError:""")
    claude_profile.apply(items)

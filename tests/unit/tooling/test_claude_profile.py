"""Required Claude bundle members, strict templates and overlay integration."""

import unittest

import claude_profile
import provider_overlay


_TEMPLATES = {
    'payload/examples/managed_repair/transport.py': (
        b"REVIEWER = 'claude-opus-5-5'",
        b"REVIEWER = 'claude-opus-5-6'"),
    'payload/scripts/cgo_live.py': (
        b"'claude-opus-5-5': 'opus'",
        b"'claude-opus-5-5': 'opus', 'claude-opus-5-6': 'opus'"),
    'payload/scripts/ccc_diagnostics.py': (
        b"'gpt-6.1-sol','gpt-6.2-sol','claude-opus-5-5'",
        b"'gpt-6.1-sol','gpt-6.2-sol','claude-opus-5-5','claude-opus-5-6'"),
    'diagnostics.py': (
        b"'gpt-6.1-sol','claude-opus-5-5'",
        b"'gpt-6.1-sol','claude-opus-5-5','claude-opus-5-6'"),
}


def _wrap(data):
    return b'# prefix\n' + data + b'\n# suffix\n'


def _items():
    return {
        key: (_wrap(before), (0o755, 0o644, 0o750, 0o640)[index])
        for index, (key, (before, _)) in enumerate(_TEMPLATES.items())
    }


class ClaudeProfileTests(unittest.TestCase):
    def test_before_after_twice_and_modes(self):
        items = _items()
        original = items.copy()
        items['unrelated.py'] = (b'unchanged', 0o600)
        claude_profile.apply(items)
        for key, (_, after) in _TEMPLATES.items():
            self.assertEqual(items[key], (_wrap(after), original[key][1]))
        self.assertEqual(items['unrelated.py'], (b'unchanged', 0o600))
        snapshot = items.copy()
        claude_profile.apply(items)
        self.assertEqual(items, snapshot)

    def test_files_may_be_individually_upgraded(self):
        for upgraded, (_, after) in _TEMPLATES.items():
            with self.subTest(upgraded=upgraded):
                items = _items()
                items[upgraded] = (_wrap(after), items[upgraded][1])
                claude_profile.apply(items)
                for key, (_, expected) in _TEMPLATES.items():
                    self.assertEqual(items[key][0], _wrap(expected))

    def test_missing_exact_member_even_with_similar_path(self):
        for key in _TEMPLATES:
            with self.subTest(key=key):
                items = _items()
                items['nearby/' + key] = items.pop(key)
                snapshot = items.copy()
                with self.assertRaises(KeyError) as error:
                    claude_profile.apply(items)
                self.assertEqual(error.exception.args, (key,))
                self.assertEqual(items, snapshot)

    def test_unexpected_duplicate_and_mixed_templates_fail_atomically(self):
        for key, (before, after) in _TEMPLATES.items():
            cases = (
                b'',
                before.replace(b'claude-opus-5-5', b'claude-opus-5-7'),
                before + b'\n' + before,
                after + b'\n' + after,
                before + b'\n' + after,
                after + b'\n' + before,
                before + b"\n'claude-opus-5-6'",
                after + b"\n'claude-opus-5-6'",
            )
            for data in cases:
                with self.subTest(key=key, data=data):
                    items = _items()
                    items[key] = (_wrap(data), items[key][1])
                    snapshot = items.copy()
                    with self.assertRaises(ValueError) as error:
                        claude_profile.apply(items)
                    self.assertIn(key, str(error.exception))
                    self.assertEqual(items, snapshot)

    def test_overlay_order_suffix_idempotence_and_modes(self):
        items = _items()
        diagnostics = 'payload/scripts/ccc_diagnostics.py'
        data, mode = items[diagnostics]
        items[diagnostics] = (data.replace(b",'gpt-6.2-sol'", b''), mode)
        live = 'payload/scripts/cgo_live.py'
        data, mode = items[live]
        items[live] = (b"'gpt-6.1-sol': 'sol'\n" + data, mode)
        transport = 'payload/examples/managed_repair/transport.py'
        data, mode = items[transport]
        items[transport] = (data + b'\n'.join((
            b'    output = bytearray()',
            b'                    require(status == 0,',
            b'                                    output.extend(chunk)',
            b'                    except BlockingIOError:',
        )), mode)
        items.update({
            'payload/scripts/cgo_peer.py': (
                b'model == WORKER\n' * 3 + b'    from cgo_usage import observe\n', 0o755),
            'payload/scripts/cgo_usage.py': (b"'gpt-6.1-sol', REVIEWER", 0o644),
            'payload/scripts/perf_observe.py': (
                b' if total is not None and hit is not None and hit > total:\n'
                b' return dict(input=sum(parts) if None not in parts else None,', 0o750),
        })
        modes = {key: mode for key, (_, mode) in items.items()}
        provider_overlay.apply(items)
        for key, (_, after) in _TEMPLATES.items():
            self.assertIn(after, items[key][0])
        self.assertEqual(items[diagnostics][0].count(b"'gpt-6.2-sol'"), 1)
        self.assertIn(b"'gpt-6.1-sol','gpt-6.2-sol', REVIEWER",
                      items['payload/scripts/cgo_usage.py'][0])
        self.assertEqual({key: mode for key, (_, mode) in items.items()}, modes)
        snapshot = items.copy()
        provider_overlay.apply(items)
        self.assertEqual(items, snapshot)


if __name__ == '__main__':
    unittest.main()

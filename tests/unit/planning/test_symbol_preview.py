from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from symbol_preview import command


@patch('symbol_preview.active', return_value=None)
class SymbolPreview(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        for name in ['lib.rs','main.c','call.cpp','Test.java','other.rs']:
            (self.root/name).write_text('other' if name == 'other.rs' else 'calc()')
        self.args = [str(self.root), 'lib.rs', '1', '1', '--',
                     'main.c', 'call.cpp', 'Test.java', 'other.rs']

    def test_semantic_and_text(self, _):
        with patch('language.tool', return_value=None), patch('language.lsp_client.query') as query:
            result = command(self.args)
            query.assert_not_called()
            self.assertEqual(result['additional'], self.args[5:8])
            self.assertEqual(result['review_before_omitting'], ['other.rs'])
        hits = [{'uri': 'Test.java'}, {'uri': 'external.c'}]
        with patch('language.query', return_value=dict(engine='lsp', result=hits)):
            result = command(self.args)
            self.assertEqual(result['semantic'], ['Test.java'])
            self.assertEqual(result['additional'], ['main.c','call.cpp'])

    def test_scope_and_change(self, _):
        (self.root/'link.rs').symlink_to(self.root/'lib.rs')
        for name in ['link.rs', '../x.rs', 'target/lib.rs', 'lib.rs', '.x.rs']:
            with self.assertRaises(ValueError):
                command(self.args+[name])
        def change(*args, **kwargs):
            (self.root/'lib.rs').write_text('different')
            return dict(engine='text', result=[], limited=True)
        with patch('language.query', side_effect=change), self.assertRaisesRegex(ValueError, 'changed'):
            command(self.args)

    def test_limited(self, _):
        with patch('language.query', return_value=dict(engine='text', result=[], limited=True)):
            self.assertEqual(command(self.args)['additional'], self.args[5:])

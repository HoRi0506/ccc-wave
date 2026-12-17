import unittest
from unittest.mock import patch, Mock
from types import SimpleNamespace
import bench_tests
import poly_review
import pulse
import candidate


class Extended(unittest.TestCase):
    def test_languages(self):
        for ext, opening in [('rs','pub fn read() {'), ('cpp','int read() {'),
                             ('h','static void read() {'), ('java','public int[] read() {'),
                             ('js','function read() {'), ('ts','function read(): void {')]:
            name = 'demo.'+ext
            with self.subTest(ext=ext):
                for length in [60, 61]:
                    source = opening + '\n' + ('  // }\n' * (length-2)) + '}'
                    result = poly_review.extend({}, {name:source})
                    self.assertEqual(result['large_functions'], [name+':read'] if length>60 else [])

    def test_counts(self):
        result = poly_review.extend({'new_cycles':[['a.py','b.py']]}, {
            'a.py':'x','c.rs':'x\r\n'*250, 'd.ts':'x\r'*251, 'notes.txt':'x\n'*251})
        self.assertEqual(result['new_cycles'],[['a.py','b.py']])
        self.assertEqual(result['large_files'],['d.ts'])
        self.assertEqual(result['checked_files'],3)

    @patch.dict("sys.modules", cgo_live=SimpleNamespace(MAX_BYTES=2048))
    def test_wire(self):
        for level, supports in [(6,True),(6,False),(5,True),(4,False)]:
            raw = dict(structure=[1,0,0,0,0], timings=[])
            live = SimpleNamespace(data={'pulse':raw}, supports_structure=supports,
                                   supports_pulse=level, _encode=lambda: b'x')
            with pulse.wire(live):
                self.assertEqual('structure' in live.data['pulse'], level==6 and supports)
            self.assertIs(live.data['pulse'],raw)

    def test_read_only_context(self):
        peers=Mock()
        peers.call.return_value = {'files':{'read.py':'changed'}}
        with self.assertRaisesRegex(ValueError,'file scope'):
            candidate.propose(peers,1,({},{}),{'files':['write.py'],'context':['read.py']},
                              {'write.py':'x','read.py':'original'},'instruction',False)
        peers.approve.assert_not_called()

    def test_hints(self):
        for values,word in [(['1','12'],'AppArmor'),(['0','0'],'zero')]:
            with patch.object(bench_tests.Path,'read_text',side_effect=values):
                self.assertIn(word,bench_tests.restriction_hint())
        with patch.object(bench_tests.sys,'platform','linux'), patch.object(bench_tests,'run',return_value='passed'), patch.object(bench_tests,'restriction_hint') as hint:
            bench_tests.preflight()
            hint.assert_not_called()

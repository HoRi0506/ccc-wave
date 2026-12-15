import fcntl
import gzip
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'wave'))
from completion import deliver_receipt
from plan import digest
from run_archive import backup, preview, restore, unpack
from run_gate import eligible
from run_index import valid


def fixture(run):
    run.mkdir(mode=0o700)
    (run/'sessions').mkdir(mode=0o700)
    (run/'.runner.lock').touch(mode=0o600)
    plan = dict(plan=dict(mode='code', tasks=[{}]))
    result = dict(state='reviewed_candidates')
    pair = dict(head=digest(plan), result=digest(result))
    docs = dict(plan=plan, result=result, approved=pair['head'], reserved=pair['head'],
                integrated=pair['result'], testing=pair['result'], checks=dict(state='verified'),
                finished=dict(pair, status='verified'), delivery=dict(pair, delivery='confirmed'))
    rows = []
    for i, stage in enumerate(('odyssey','confirm','work','review','checks','final','result')):
        lane = int(stage in ('work','review','final'))
        rows.append([stage, lane, 0, 'verified'])
        if stage not in ('checks','result'):
            session = str(i)*64
            docs[f'{stage}-{lane}'] = dict(reply=dict(verdict='pass'), session=session)
            (run/'sessions'/session).touch(mode=0o600)
    docs['frame'] = dict(revision=1, demo=False, rows=rows)
    for key, value in docs.items():
        path = run/(key+'.json')
        path.write_text(json.dumps(value))
        path.chmod(0o600)
    return docs


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.run = self.root/'run'
        self.docs = fixture(self.run)
        self.target = self.root/'backup'
        self.out = self.root/'recovered'

    def copy(self):
        snap = preview(self.run, 0)['snapshot']
        return backup(self.run, 0, snap, self.target)['sha256']

    def test_roundtrip_no_overwrite(self):
        checksum = self.copy()
        data = restore(self.target, checksum, self.out)
        self.assertEqual(data['snapshot'], preview(self.run, 0)['snapshot'])
        for path in self.out.rglob('*.record'):
            self.assertEqual(path.read_bytes(), (self.run/path.relative_to(self.out).with_suffix('')).read_bytes())
        self.assertFalse((self.out/'plan.json').exists())
        with self.assertRaises(FileExistsError):
            restore(self.target, checksum, self.out)
        with self.assertRaises(FileExistsError):
            self.copy()

    def test_changed_or_stale(self):
        with self.assertRaises(ValueError):
            preview(self.run, 1)
        snap = preview(self.run, 0)['snapshot']
        (self.run/'frame.json').write_text(json.dumps(self.docs['frame'])+' ')
        with self.assertRaises(ValueError):
            backup(self.run, 0, snap, self.target)
        self.assertFalse(self.target.exists())

    def test_markers_and_locks(self):
        for name in ('PIN','AUDIT','STOP','revision-2','runner.json','interrupted.json'):
            path = self.run/name
            path.touch(mode=0o600)
            with self.assertRaises(ValueError):
                preview(self.run, 0)
            path.unlink()
        for name in ('.runner.lock','.child-'+'d'*32+'.lock'):
            path = self.run/name
            path.touch(mode=0o600)
            with path.open() as f:
                fcntl.flock(f, fcntl.LOCK_EX)
                with self.assertRaises(BlockingIOError):
                    preview(self.run, 0)

    def test_links_and_missing_receipt(self):
        path = self.run/'delivery.json'
        path.unlink()
        with self.assertRaises(ValueError):
            preview(self.run, 0)
        path.symlink_to(self.run/'finished.json')
        with self.assertRaises(OSError):
            preview(self.run, 0)

    def test_replay_pending_disables_copy(self):
        with patch('pending_delivery.note'):
            for state in ('pending','confirmed'):
                peers = Mock()
                peers.complete.return_value = state
                deliver_receipt(self.run, self.docs['finished'], peers)
                if state == 'pending':
                    with self.assertRaises(ValueError):
                        preview(self.run, 0)
                else:
                    self.assertEqual(preview(self.run, 0)['state'], 'eligible')

    def test_bad_digest_or_modified_content(self):
        self.copy()
        with self.assertRaises(ValueError):
            restore(self.target, '0'*64, self.out)
        self.assertFalse(self.out.exists())
        body = json.loads(gzip.decompress(self.target.read_bytes()))
        body['data']['plan.json'] = 'e30='
        raw = gzip.compress(json.dumps(body).encode())
        with self.assertRaises(ValueError):
            unpack(raw, hashlib.sha256(raw).hexdigest())

    def test_index(self):
        for name in ['plan.json','review-1.json','sessions/'+'1'*64]:
            self.assertTrue(valid({name:'a'*64}))
        for name in ['../x.json','/foo.json','sessions/abc','x/y.json','.a.json','a..json']:
            self.assertFalse(valid({name:'a'*64}))
        self.assertFalse(valid({'a.json':'A'*64}))
        self.assertFalse(valid({}))
    def test_gate(self):
        head,result='a'*64,'b'*64
        receipt=dict(head=head,result=result,status='verified')
        delivery=dict(head=head,result=result,delivery='confirmed')
        self.assertTrue(eligible(receipt,delivery,head,result))
        for d in [None,dict(delivery,delivery='pending'),dict(delivery,result=head),dict(delivery,x=1)]:
            self.assertFalse(eligible(receipt,d,head,result))
        self.assertFalse(eligible(dict(receipt,status='anchor'),delivery,head,result))

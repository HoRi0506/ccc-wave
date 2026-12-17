import os
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch, Mock

from prompt_bytes import prompt_bytes
from repair_session import dispatch


class Minimum(unittest.TestCase):
    def test_threshold_and_cleanup(self):
        peers=SimpleNamespace(lock=threading.Lock(),pins=[],assignment=True,
                              repair_answers=True,turn=Mock(return_value=0))
        role={'provider':'codex','role':'work'}
        data=dict(task={},sources={'a':'x'*1200})
        prompt=prompt_bytes('files',data)
        result=dict(files={'a':'b'})
        normal=Mock(return_value=('normal',{}))
        def call():
            return dispatch(peers,'work',1,role,data,prompt,lambda:False,normal)[0]
        with patch.dict(os.environ,CCC_CODEX_REPAIR_FORK='1'),patch(
                'codex_fork.invoke',return_value=('first',result)) as worker:
            for value in ('', '+1','00','01',' 5','２','131073',str(len(prompt)+1)):
                os.environ['CCC_CODEX_REPAIR_MIN_BYTES']=value
                self.assertEqual(call(),'normal')
            worker.assert_not_called()
            os.environ['CCC_CODEX_REPAIR_MIN_BYTES']=str(len(prompt))
            self.assertEqual(call(),'first')
            cwd=worker.call_args.kwargs['cwd']
            peers.turn.return_value=1
            data.update(previous=result,findings=['change'])
            prompt=prompt_bytes('files',data)
            os.environ['CCC_CODEX_REPAIR_MIN_BYTES']='131072'
            self.assertEqual(call(),'normal')
            self.assertFalse(os.path.exists(cwd))
            worker.assert_called_once()

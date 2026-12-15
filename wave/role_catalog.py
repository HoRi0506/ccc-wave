"""Metadata for portable planning. Only a requested role loads its prompt."""
import hashlib
from pathlib import Path

from plan import require, selection
from role_hashes import VERSION, HASHES

ROOT = Path(__file__).with_name('roles')
ROLES = {
    'planner': ('목표와 작업 분할, 검증 기준 설계', 'planner', ('codex',)),
    'codex-worker': ('범위가 정해진 구현과 수정', 'worker', ('codex',)),
    'claude-worker': ('범위가 정해진 구현과 수정', 'worker', ('claude',)),
    'test-writer': ('경계값과 회귀 시험 작성', 'worker', ('codex','claude')),
    'claude-odyssey': ('계획과 Codex 결과의 독립 검수', 'reviewer', ('claude',)),
    'codex-verifier': ('Claude 결과의 독립 검수', 'reviewer', ('codex',)),
}


def describe(name, provider):
    require(name in ROLES and name in HASHES, 'missing role')
    purpose,kind,providers = ROLES[name]
    require(provider in providers,'role provider mismatch')
    profile = (dict(provider='codex',model='current-chat',effort='inherited')
               if kind=='planner' else selection(provider,kind=='reviewer'))
    return dict(id=name,version=VERSION,purpose=purpose,role=kind,
                instructions_sha256=HASHES[name],tools=[],**profile)


def catalog():
    require(ROLES.keys()==HASHES.keys(),'incomplete role catalog')
    return [describe(name,p) for name,(_,_,providers) in ROLES.items() for p in providers]


def instructions(name):
    require(name in ROLES and name in HASHES,'unknown role')
    path = ROOT/(name+'.md')
    require(not ROOT.is_symlink() and not path.is_symlink() and path.is_file(),'missing instructions')
    body = path.read_bytes()
    require(hashlib.sha256(body).hexdigest()==HASHES[name],'role instructions changed')
    return body.decode()

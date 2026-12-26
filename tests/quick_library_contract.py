import sqlite3
import tempfile
from pathlib import Path
from cryptography.fernet import Fernet
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from quick_store import run
old = run

with tempfile.TemporaryDirectory() as tmp:
    db=Path(tmp)/'notes.db'
    key=Fernet.generate_key().decode()
    def call(action='browse',**data):
        return run(db,key,action,data)
    for n in range(25):
        old(db,key,'save',dict(uid=str(n),text='仅此一条 Alpha #工作/项目/甲' if not n else str(n)))
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE notes SET created='2000-01-01' WHERE id=25")
    conn.close()
    assert call()['items'][0]['id']==24
    assert call(tag='工作',q='仅此 alpha')['total']==1
    call('pin',id=25,pinned=True)
    assert call()['items'][0]['id']==25
    call('pin',id=25,pinned=False)
    assert call(page=2)['items'][-1]['id']==25
    call('tags',id=1,tags=['保密分类/甲','保密分类/乙'])
    assert dict(call()['counts'])['保密分类']==1
    assert '保密分类'.encode() not in db.read_bytes()
    assert old(db,key,'list',dict(before=2))['items'][0][1].startswith('仅此')
    old(db,key,'delete',dict(id=1))
    assert call(tag='保密分类')['total']==0
    assert call('pin',id=1,pinned=True)['error']==404
    print('PASS library')


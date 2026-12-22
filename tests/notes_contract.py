"""Run in isolation with python -m tests.notes_contract."""
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

from cryptography.fernet import Fernet
from fastapi import FastAPI
from fastapi.testclient import TestClient


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    with tempfile.TemporaryDirectory() as folder:
        os.environ['APP_DB_PATH'] = str(Path(folder) / 'notes.db')
        os.environ['APP_ENCRYPTION_KEY'] = Fernet.generate_key().decode()
        from app import notes, config
        assert config.DB_PATH == Path(folder) / 'notes.db'
        with sqlite3.connect(config.DB_PATH) as live:
            live.execute('CREATE TABLE business(id INTEGER)')
        original = config.DB_PATH.read_bytes()
        separate = Path(folder) / 'notes.db.notes.sqlite3'
        app = FastAPI()
        app.include_router(notes.router)

        @app.middleware('http')
        async def authenticate(request, call_next):
            if 'signed' in request.headers:
                request.state.session = {'csrf_token': 'test'}
            return await call_next(request)

        @app.get('/control')
        def control():
            return {'ok': True}

        client = TestClient(app)
        assert client.get('/notes').status_code == 401
        assert not separate.exists()
        client.headers['signed'] = 'yes'
        key = config.APP_ENCRYPTION_KEY
        config.APP_ENCRYPTION_KEY = 'invalid'
        assert client.get('/notes').status_code == 503
        assert client.get('/control').is_success
        config.APP_ENCRYPTION_KEY = key
        from app.notes_seed import TITLE
        with sqlite3.connect(config.DB_PATH) as live:
            live.execute('BEGIN EXCLUSIVE')
            assert client.get('/notes').text.count(TITLE) == 1
        assert separate.exists()
        article = client.get('/notes/1').text
        assert '正文参考资料' in article and article.count('<table>') >= 8
        assert list(notes.blocks('| A | B |\n| --- | --- |\n| C | D |')) == [[['A', 'B'], ['C', 'D']]]
        assert '新建笔记' in client.get('/notes/new').text
        assert client.post('/notes/save').status_code == 403
        data = dict(title='测试长文', body='<script>bad()</script>', csrf='test')
        assert '&lt;script&gt;' in client.post('/notes/save', data=data).text
        assert '测试长文' in client.get('/notes', params={'q':'长文'}).text
        data.update(note_id=1, revision=1, body='已修改')
        assert '已修改' in client.post('/notes/save', data=data).text
        assert client.post('/notes/save', data=data).status_code == 409
        assert client.get('/notes').text.count('测试长文') == 2
        assert '已修改' in client.get('/notes/1?edit=1').text
        assert client.post('/notes/save', data=dict(data, revision=2, action='archive')).is_success
        assert '恢复' in client.get('/notes/1').text
        assert '编辑' in client.post('/notes/save', data=dict(data, revision=3, action='restore')).text
        with sqlite3.connect(separate) as conn:
            assert '已修改' not in conn.execute('SELECT body_enc FROM personal_notes WHERE id=1').fetchone()[0]

        from unittest.mock import patch
        with patch.object(notes, '_worker', Path(folder) / 'missing.py'):
            assert client.get('/notes').status_code == 503
            assert client.get('/control').is_success
        separate.write_bytes(b'corrupt note database')
        assert client.get('/notes').status_code == 503
        assert client.get('/control').is_success
        assert config.DB_PATH.read_bytes() == original


if __name__ == '__main__':
    main()

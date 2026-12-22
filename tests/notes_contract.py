"""Run in isolation with python -m tests.notes_contract."""
import os
import tempfile
from pathlib import Path

from cryptography.fernet import Fernet
from fastapi import FastAPI
from fastapi.testclient import TestClient


def main():
    with tempfile.TemporaryDirectory() as folder:
        os.environ['APP_DB_PATH'] = str(Path(folder) / 'notes.db')
        os.environ['APP_ENCRYPTION_KEY'] = Fernet.generate_key().decode()
        from app import notes, config
        assert config.DB_PATH == Path(folder) / 'notes.db'
        app = FastAPI()
        app.include_router(notes.router)

        @app.middleware('http')
        async def authenticate(request, call_next):
            if 'signed' in request.headers:
                request.state.session = {'csrf_token': 'test'}
            return await call_next(request)

        key = config.APP_ENCRYPTION_KEY
        config.APP_ENCRYPTION_KEY = 'invalid'
        notes.ensure_notes_schema()
        with notes.db() as conn:
            assert not conn.execute('SELECT 1 FROM personal_notes').fetchone()
        config.APP_ENCRYPTION_KEY = key
        notes.ensure_notes_schema()
        notes.ensure_notes_schema()
        client = TestClient(app)
        assert client.get('/notes').status_code == 401
        client.headers['signed'] = 'yes'
        assert client.get('/notes').text.count(notes.TITLE) == 1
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
        notes.ensure_notes_schema()
        assert '已修改' in client.get('/notes/1?edit=1').text
        assert client.post('/notes/save', data=dict(data, revision=2, action='archive')).is_success
        assert '恢复' in client.get('/notes/1').text
        assert '编辑' in client.post('/notes/save', data=dict(data, revision=3, action='restore')).text
        with notes.db() as conn:
            assert '已修改' not in conn.execute('SELECT body_enc FROM personal_notes WHERE id=1').fetchone()[0]


if __name__ == '__main__':
    main()

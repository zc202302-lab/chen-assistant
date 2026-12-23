import tempfile, os,sys,sqlite3
from pathlib import Path
from cryptography.fernet import Fernet
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
def main():
    with tempfile.TemporaryDirectory() as folder:
        path=Path(folder)/'app.db'
        os.environ.update(APP_DB_PATH=str(path),APP_USERNAME='integration',APP_PASSWORD_SALT='dGVzdHNhbHQ=',APP_PASSWORD_HASH='x',APP_SESSION_SECRET='test',APP_SECURE_COOKIE='0',APP_ENCRYPTION_KEY=Fernet.generate_key().decode())
        from fastapi.testclient import TestClient
        from app.main import app
        from app.security import create_session
        from app import notes
        with TestClient(app) as client:
            assert not Path(str(path)+'.notes.sqlite3').exists()
            token,csrf,_=create_session()
            client.cookies.set('session_token',token)
            with ThreadPoolExecutor(max_workers=2) as pool:
                results=list(pool.map(lambda x:client.get('/notes').status_code,range(2)))
            print(results)
            assert results==[200,200]
            assert client.get('/notes').text.count('AI 应用前沿与个人学习路线')==1
            assert client.get('/notes/1').text.count('<table>')==10
            with sqlite3.connect(path) as conn:
                assert not conn.execute("select name from sqlite_master where name='personal_notes'").fetchall()
            with patch.object(notes,'_worker',Path(folder)/'broken'):
                assert client.get('/notes').status_code==503
                for url in ['/health','/','/work','/info','/life']:
                    r=client.get(url)
                    print(url,r.status_code)
                    assert r.status_code==200 and 'notes.css' not in r.text


if __name__ == "__main__":
    main()

"""Shortcut API round trip, never opens the production database."""
import asyncio
import json
import sqlite3
import tempfile
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException, Request
from app import quick_notes as notes


def run_capture_checks():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / 'isolated.db'

        @contextmanager
        def database(immediate=False):
            conn = sqlite3.connect(path)
            conn.row_factory = sqlite3.Row
            try:
                with conn:
                    conn.execute("CREATE TABLE IF NOT EXISTS app_meta(key TEXT PRIMARY KEY,value TEXT)")
                    yield conn
            finally:
                conn.close()

        def post(handler, payload, auth='', csrf='test'):
            async def receive():
                return {'type':'http.request','body':json.dumps(payload).encode(),'more_body':False}
            request = Request({'type':'http','method':'POST','path':'/api/quick-notes',
                               'headers':[(b'authorization',auth.encode()),(b'x-csrf-token',csrf.encode())]}, receive)
            request.state.session = {'csrf_token':'test'}
            try:
                return json.loads(asyncio.run(handler(request)).body)
            except HTTPException as exc:
                return exc.status_code

        with patch.object(notes,'db',database), patch.object(notes.config,'DB_PATH',path,create=True), \
                patch.object(notes.config,'APP_ENCRYPTION_KEY','test-key',create=True):
            manage, upload = notes.quick_library, notes.quick_sync
            issue = {'action':'shortcut_issue'}
            assert post(manage,issue,csrf='invalid') == 403
            assert post(manage,{'action':'shortcut_status'}) == {'enabled':False}
            token = post(manage,issue)['token']
            auth = 'Bearer '+token
            assert post(manage,{'action':'shortcut_status'}) == {'enabled':True}
            assert token.encode() not in path.read_bytes()
            assert post(upload,{'text':'untrusted'}) == 401
            assert post(upload,{'text':' '},auth) == 400
            assert post(upload,{'action':'remove','id':1,'text':'blocked'},auth) == 400
            assert post(upload,{'text':'x'*131073},auth) == 413
            item = {'text':'灵感 #读书','shared':'https://example.org/a','uid':'a'*32}
            assert post(upload,item,auth) == {'ok':True}
            assert post(upload,item,auth) == {'ok':True}
            assert post(upload,{'text':'独立记录','shared':''},auth) == {'ok':True}
            assert post(upload,{'shared':'https://example.org/b'},auth) == {'ok':True}
            page = notes.call('page',{'before':2**63-1})
            assert [x['text'] for x in page['items']] == [
                'https://example.org/b','独立记录','灵感 #读书\n\nhttps://example.org/a']
            fresh = 'Bearer '+post(manage,issue)['token']
            assert post(upload,item,auth) == 401
            assert post(manage,{'action':'shortcut_revoke'}) == {'enabled':False}
            assert post(upload,item,fresh) == 401

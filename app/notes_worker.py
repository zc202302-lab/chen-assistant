"""One-shot storage worker. No application imports, sessions or network listener."""
from contextlib import closing
from datetime import datetime, timezone
import json
import os
import sqlite3
import sys

from cryptography.fernet import Fernet


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def ensure_notes_schema(conn, cipher):
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='personal_notes'").fetchone():
        return
    from notes_seed import TITLE, BODY
    # First creation and seed are a single transaction, even on concurrent visits.
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")
    conn.execute("""CREATE TABLE IF NOT EXISTS personal_notes (
        id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL,
        body_enc TEXT NOT NULL, updated TEXT NOT NULL,
        revision INTEGER NOT NULL DEFAULT 1, archived INTEGER NOT NULL DEFAULT 0
    )""")
    if not conn.execute('SELECT 1 FROM personal_notes LIMIT 1').fetchone():
        conn.execute('INSERT INTO personal_notes(title,body_enc,updated) VALUES(?,?,?)',
                     (TITLE, cipher.encrypt(BODY.encode()).decode(), now_iso()))


def run(conn, cipher, op, data):
    if op == 'list':
        rows = conn.execute(
            """SELECT id,title,updated FROM personal_notes
               WHERE archived=? AND instr(lower(title),lower(?))>0
               ORDER BY updated DESC,id DESC""", (data['archived'], data['q']))
        return {'items': [dict(row) for row in rows]}
    note_id = data['note_id']
    if op == 'read':
        row = conn.execute('SELECT * FROM personal_notes WHERE id=?', (note_id,)).fetchone()
        if not row:
            return {'error': 404}
        note = dict(row)
        note['body'] = cipher.decrypt(note.pop('body_enc').encode()).decode()
        return {'note': note}
    revision = data['revision']
    if op in ('archive', 'restore'):
        target = int(op == 'archive')
        changed = conn.execute(
            """UPDATE personal_notes SET archived=?,revision=revision+1
               WHERE id=? AND revision=? AND archived=?""", (target, note_id, revision, 1-target))
    elif op == 'save':
        values = (data['title'], cipher.encrypt(data['body'].encode()).decode(), now_iso())
        if not note_id:
            created = conn.execute(
                'INSERT INTO personal_notes(title,body_enc,updated) VALUES(?,?,?)', values)
            return {'id': created.lastrowid}
        changed = conn.execute(
            """UPDATE personal_notes SET title=?,body_enc=?,updated=?,revision=revision+1
               WHERE id=? AND revision=? AND archived=0""", values + (note_id, revision))
    else:
        return {'error': 400}
    return {'id': note_id} if changed.rowcount else {'error': 409}


if __name__ == '__main__':
    os.umask(0o077)
    request = json.load(sys.stdin.buffer)
    cipher = Fernet(request['key'].encode())
    with closing(sqlite3.connect(request['path'], timeout=2)) as conn, conn:
        conn.row_factory = sqlite3.Row
        if request['op'] not in ('list', 'read'):
            conn.execute('BEGIN IMMEDIATE')
        ensure_notes_schema(conn, cipher)
        result = run(conn, cipher, request['op'], request['data'])
    print(json.dumps(result))

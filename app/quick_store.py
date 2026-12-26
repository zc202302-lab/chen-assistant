"""Standalone quick-note store. One JSON request on stdin, no app imports."""
import json
import sqlite3
import sys
from cryptography.fernet import Fernet


def run(path, key, action, data):
    cipher = Fernet(key.encode())
    def encode(value):
        return cipher.encrypt(value.encode())
    def decode(value):
        return cipher.decrypt(value).decode()
    con = sqlite3.connect(path, timeout=2)
    try:
        with con:
            con.execute('BEGIN IMMEDIATE')
            con.execute("""CREATE TABLE IF NOT EXISTS notes(
                id INTEGER PRIMARY KEY AUTOINCREMENT, uid TEXT UNIQUE NOT NULL, body BLOB,
                created TEXT DEFAULT (datetime('now','+8 hours')))""")
            if action == 'list':
                rows = con.execute('SELECT id,body,created FROM notes WHERE body IS NOT NULL AND id<? ORDER BY id DESC LIMIT 21', (data['before'],)).fetchall()
                return dict(items=[(i,decode(b),t) for i,b,t in rows[:20]], older=rows[19][0] if len(rows)>20 else None)
            if action == 'delete':
                con.execute('UPDATE notes SET body=NULL WHERE id=?', (data['id'],))
                return {}
            if action != 'save':
                return dict(error=400)
            con.execute('INSERT OR IGNORE INTO notes(uid,body) VALUES(?,?)',
                        (data['uid'],encode(data['text'])))
            return dict(ok=True,uid=data['uid'])
    finally:
        con.close()


if __name__ == '__main__':
    print(json.dumps(run(*json.load(sys.stdin.buffer))))

"""Standalone quick-note store. One JSON request on stdin, no app imports."""
import json
import sqlite3
import sys
import re
from cryptography.fernet import Fernet


TAG = re.compile(r'[\w.-]+(?:/[\w.-]+)*')
INLINE = re.compile(r'(?<!\S)#([\w.-]+(?:/[\w.-]+)*)')
PAGE = 20


def library(db, cipher, action, data):
    if action in ('pin', 'tags'):
        i = data.get('id')
        if type(i) is not int or not 0 < i < 2**63:
            return dict(error=400)
        db.execute('BEGIN IMMEDIATE')
        if not db.execute('SELECT 1 FROM notes WHERE id=? AND body IS NOT NULL', (i,)).fetchone():
            return {'error': 404}
        db.execute('INSERT OR IGNORE INTO note_meta(note_id) VALUES(?)', (i,))
        if action == 'pin':
            if type(data.get('pinned')) is not bool:
                return dict(error=400)
            db.execute('UPDATE note_meta SET pinned=? WHERE note_id=?', (data['pinned'], i))
        else:
            tags = data.get('tags')
            if not isinstance(tags, list) or len(tags)>100 or any(
                not isinstance(t,str) or len(t)>128 or not TAG.fullmatch(t) for t in tags):
                return dict(error=400)
            blob = cipher.encrypt(json.dumps(sorted(set(tags))).encode())
            db.execute('UPDATE note_meta SET tags=? WHERE note_id=?', (blob,i))
        return {'ok': True}
    if action != 'browse':
        return dict(error=400)
    q, tag, page = data.get('q',''), data.get('tag',''), data.get('page',1)
    if not isinstance(q,str) or len(q)>256 or not isinstance(tag,str) or type(page)!=int or page<1:
        return dict(error=400)
    words = q.casefold().split()
    counts, items, total = {}, [], 0
    rows = db.execute("""SELECT id,body,created,coalesce(pinned,0),tags
        FROM notes LEFT JOIN note_meta ON note_id=id WHERE body IS NOT NULL AND id < ?
        ORDER BY 4 DESC,created DESC,id DESC""", (data.get("before", 2**63-1),))
    for i, body, created, pinned, blob in rows:
        text = cipher.decrypt(body).decode()
        tags = json.loads(cipher.decrypt(blob)) if blob else sorted(set(
            t for t in INLINE.findall(text) if len(t)<=128))[:100]
        paths = set()
        for t in tags:
            parts = t.split('/')
            paths.update('/'.join(parts[:n]) for n in range(1,len(parts)+1))
        for p in paths:
            counts[p] = counts.get(p,0)+1
        if tag and tag not in paths:
            continue
        value = (text+'\n'+'\n'.join('#'+t for t in tags)).casefold()
        if not all(w in value for w in words):
            continue
        if (page-1)*PAGE <= total < page*PAGE:
            items.append(dict(id=i,text=text,created=created,pinned=bool(pinned),tags=tags))
        total += 1
    return dict(items=items,counts=sorted(counts.items(), key=lambda pair: pair[0].split("/")),total=total,pages=(total+PAGE-1)//PAGE)


def run(path, key, action, data):
    cipher = Fernet(key.encode())
    def encode(value):
        return cipher.encrypt(value.encode())
    def decode(value):
        return cipher.decrypt(value).decode()
    con = sqlite3.connect(path, timeout=2)
    try:
        with con:

            con.execute("""CREATE TABLE IF NOT EXISTS notes(
                id INTEGER PRIMARY KEY AUTOINCREMENT, uid TEXT UNIQUE NOT NULL, body BLOB,
                created TEXT DEFAULT (datetime('now','+8 hours')))""")
            con.execute("""CREATE TABLE IF NOT EXISTS note_meta(
                note_id INTEGER PRIMARY KEY, pinned INTEGER DEFAULT 0, tags BLOB)""")
            if action in ('pin','tags','browse'):
                return library(con, cipher, action, data)
            if action == 'list':
                rows = con.execute('SELECT id,body,created FROM notes WHERE body IS NOT NULL AND id<? ORDER BY id DESC LIMIT 21', (data['before'],)).fetchall()
                return dict(items=[(i,decode(b),t) for i,b,t in rows[:20]], older=rows[19][0] if len(rows)>20 else None)
            if action == 'delete':
                con.execute('DELETE FROM note_meta WHERE note_id=?', (data['id'],))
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

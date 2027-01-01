"""Standalone quick-note store. One JSON request on stdin, no app imports."""

import hashlib
import io
import posixpath
import zipfile
from contextlib import closing
from datetime import datetime
from html.parser import HTMLParser
import json
import sqlite3
import sys
import re
import base64
from cryptography.fernet import Fernet


def valid(d):
    tags = d.get("tags")
    return (
        type(d.get("id")) is int
        and 0 <= d["id"] < 2**63
        and type(d.get("star")) is bool
        and isinstance(tags, list)
        and len(tags) <= 100
        and all(
            isinstance(t, str)
            and len(t) <= 128
            and re.fullmatch(r"[\w.，！（）-]+(?:/[\w.，！（）-]+)*", t)
            for t in tags
        )
    )


def current(db, d):
    row = db.execute(
        """SELECT coalesce(rev,0) FROM notes LEFT JOIN journal USING(id)
                      WHERE id=? AND body IS NOT NULL""",
        (d["id"],),
    ).fetchone()
    return row and row[0] == d.get("rev")


def update_meta(db, encode, d):
    db.execute(
        "INSERT OR REPLACE INTO note_meta(note_id,pinned,tags) VALUES(?,?,?)",
        (d["id"], int(d["star"]), encode(json.dumps(d["tags"]))),
    )
    db.execute("INSERT OR IGNORE INTO journal(id) VALUES(?)", (d["id"],))
    db.execute("UPDATE journal SET rev=rev+1 WHERE id=?", (d["id"],))


class FlomoParser(HTMLParser):
    """Read the export as data only. Never render HTML or fetch attachments."""
    def __init__(self):
        super().__init__()
        self.rows = []
        self.stack = []
        self.note = None
        self.section = None
        self.lists = []
        self.prefix = ""

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "div":
            cls = attrs.get("class", "")
            self.stack.append(cls)
            if cls == "memo":
                if self.note is not None or len(self.rows) >= 10000:
                    raise ValueError()
                self.note = dict(tags=json.loads(attrs.get("data-tags", "[]")),
                                 time=[], content=[], images=[])
            elif self.note is not None and cls in ("time", "content", "files"):
                self.section = cls
            return
        if not self.note:
            return
        if self.section == "files" and tag == "img":
            self.note["images"].append(attrs["src"])
        if self.section != "content":
            return
        if tag in ("ul", "ol"):
            if len(self.lists) >= 20:
                raise ValueError()
            self.lists.append(int(attrs.get("start", 1)) if tag == "ol" else None)
        elif tag == "li":
            num = self.lists[-1]
            self.prefix = "  " * (len(self.lists)-1) + ("• " if num is None else f"{num}. ")
            if num is not None:
                self.lists[-1] += 1
        elif tag == "br":
            self.note["content"].append("\n")

    def handle_data(self, value):
        if self.note and self.section in ("time", "content"):
            self.note[self.section].append(self.prefix + value)
            self.prefix = ""

    def handle_endtag(self, tag):
        if tag == "div":
            cls = self.stack.pop()
            if cls == "memo":
                self.rows.append(self.note)
                self.note = None
            if cls == self.section:
                self.section = None
        elif self.section == "content":
            if tag == "p":
                self.note["content"].append("\n")
            elif tag in ("ol", "ul"):
                self.lists.pop()
            elif tag == "li":
                self.prefix = ""


def flomo_rows(data):
    raw = base64.b64decode(data["source"], validate=True)
    archive = None
    if raw.startswith(b"PK"):
        archive = zipfile.ZipFile(io.BytesIO(raw))
        pages = [f for f in archive.namelist() if f.lower().endswith(".html")]
        if len(pages) != 1 or archive.getinfo(pages[0]).file_size > 8000000:
            raise ValueError()
        raw = archive.read(pages[0])
        folder = posixpath.dirname(pages[0])
    parser = FlomoParser()
    parser.feed(raw.decode("utf-8-sig"))
    parser.close()
    if not parser.rows or parser.note or parser.stack:
        raise ValueError()
    rows, counts, total = [], {}, 0
    for item in parser.rows:
        created = "".join(item["time"]).strip()
        datetime.strptime(created, "%Y-%m-%d %H:%M:%S")
        text = "".join(item["content"]).rstrip("\n")
        tags = item["tags"]
        if not text.strip() or len(text)>1250000 or not valid(dict(id=0, star=False, tags=tags)):
            raise ValueError()
        tags = [t for t in tags if not any(u.startswith(t+"/") for u in tags)]
        key = hashlib.sha256((created+"\0"+text).encode()).hexdigest()
        counts[key] = counts.get(key,0)+1
        uid = f"flomo:{key}:{counts[key]}"
        photo = None
        if archive and item["images"]:
            if len(item["images"]) != 1:
                raise ValueError()
            name = posixpath.join(folder,item["images"][0])
            total += archive.getinfo(name).file_size
            if total > 16000000:
                raise ValueError()
            blob = archive.read(name)
            if blob.startswith(b"\x89PNG\r\n\x1a\n"):
                mime = "png"
            elif blob.startswith(b"\xff\xd8\xff"):
                mime = "jpeg"
            else:
                raise ValueError()
            photo = "data:image/"+mime+";base64,"+base64.b64encode(blob).decode()
        rows.append((created,uid,text,tags,photo))
    return sorted(rows, key=lambda row:row[0])


def import_flomo(con, path, rows, encode, decode, commit):
    existing = dict(con.execute("SELECT uid,id FROM notes WHERE uid LIKE 'flomo:%'"))
    new = [row for row in rows if row[1] not in existing]
    result = dict(total=len(rows), skipped=len(rows)-len(new), added=0, verified=0,
                  images=sum(bool(r[4]) for r in rows), first=rows[0][0], last=rows[-1][0])
    if not commit:
        return result
    if new:
        # The caller holds BEGIN IMMEDIATE. Back up the last committed encrypted state.
        target = str(path)+".before-flomo-"+datetime.now().strftime("%Y%m%d%H%M%S%f")
        with closing(sqlite3.connect(path)) as source, closing(sqlite3.connect(target)) as backup:
            source.backup(backup)
        for created,uid,text,tags,photo in new:
            i = con.execute("INSERT INTO notes(uid,created,body) VALUES(?,?,?)",
                            (uid,created,encode(text))).lastrowid
            update_meta(con,encode,dict(id=i,star=False,tags=tags))
            if photo:
                con.execute("UPDATE journal SET photo=? WHERE id=?", (encode(photo),i))
        result["added"] = len(new)
    for created,uid,text,tags,photo in rows:
        entry = con.execute("""SELECT created,body,tags,photo FROM notes n
            JOIN journal j ON j.id=n.id JOIN note_meta m ON m.note_id=n.id
            WHERE n.uid=?""",(uid,)).fetchone()
        if entry and entry[0]==created and decode(entry[1])==text and json.loads(decode(entry[2]))==tags and (decode(entry[3]) if entry[3] else None)==photo:
            result["verified"] += 1
        elif uid not in existing:
            raise ValueError("Import verification failed")
    return result


def run(path, key, action, data):
    cipher = Fernet(key.encode())

    def encode(value):
        return cipher.encrypt(value.encode())

    def decode(value):
        return cipher.decrypt(value).decode()

    if action in ("flomo_preview","flomo_import"):
        try:
            rows = flomo_rows(data)
        except (ValueError, TypeError, KeyError, IndexError, zipfile.BadZipFile, RuntimeError):
            return dict(error=400)
    con = sqlite3.connect(path, timeout=2)
    try:
        with con:
            con.execute("BEGIN IMMEDIATE")
            con.execute("""CREATE TABLE IF NOT EXISTS notes(
                id INTEGER PRIMARY KEY AUTOINCREMENT, uid TEXT UNIQUE NOT NULL, body BLOB,
                created TEXT DEFAULT (datetime('now','+8 hours')))""")
            con.execute("""CREATE TABLE IF NOT EXISTS note_meta(
                note_id INTEGER PRIMARY KEY, pinned INTEGER DEFAULT 0, tags BLOB)""")
            con.execute(
                """CREATE TABLE IF NOT EXISTS journal(
                id INTEGER PRIMARY KEY, rev INTEGER DEFAULT 0, changed TEXT, photo BLOB)"""
            )
            if action in ("flomo_preview","flomo_import"):
                return import_flomo(con,path,rows,encode,decode,action=="flomo_import")
            if action in ("page", "tag_pin", "classify"):
                con.execute("CREATE TABLE IF NOT EXISTS journal_tags(id INTEGER PRIMARY KEY, pins BLOB)")
                saved = con.execute("SELECT pins FROM journal_tags WHERE id=1").fetchone()
                pins = json.loads(decode(saved[0])) if saved else []

                def persist(values):
                    con.execute("INSERT OR REPLACE INTO journal_tags VALUES(1,?)",
                                (encode(json.dumps(list(dict.fromkeys(values)))),))

            if action == "tag_pin":
                tag = data.get("tag")
                if not valid(dict(id=0, tags=[tag], star=False)) or type(data.get("active")) is not bool:
                    return dict(error=400)
                pins = [t for t in pins if t != tag]
                if data["active"]:
                    pins.insert(0, tag)
                persist(pins)
                return dict(pins=pins)
            if action == "page":
                before = data.get("before")
                if type(before) != int or not 0 < before < 2**63:
                    return dict(error=400)
                rows = con.execute(
                    """SELECT n.id,body,created,tags,pinned,coalesce(rev,0),
                    changed,photo IS NOT NULL FROM notes n
                    LEFT JOIN note_meta m ON m.note_id=n.id LEFT JOIN journal j ON j.id=n.id
                    WHERE body IS NOT NULL AND n.id<? ORDER BY n.id DESC LIMIT 51""",
                    (before,),
                )
                items, size = [], 0
                for i, b, c, t, p, v, u, h in rows:
                    if len(items) == 50 or size > 1500000:
                        return dict(items=items, pins=pins, older=items[-1]["id"])
                    size += len(b)
                    items.append(
                        dict(
                            id=i,
                            text=decode(b),
                            created=c,
                            tags=json.loads(decode(t)) if t else None,
                            star=bool(p),
                            rev=v,
                            changed=u,
                            photo=bool(h),
                        )
                    )
                return dict(items=items, pins=pins, older=None)
            if action == "classify":
                changes = data.get("changes")
                if not isinstance(changes, list) or not 0 < len(changes) <= 5000:
                    return dict(error=400)
                for row in changes:
                    if not isinstance(row, dict) or not valid(row):
                        return dict(error=400)
                    if not current(con, row):
                        return dict(error=409)
                if "rename" in data:
                    pair = data["rename"]
                    if not valid(dict(id=0, tags=pair, star=False)) or len(pair) != 2:
                        return dict(error=400)
                    old, new = pair
                    persist([new + t[len(old):] if t == old or t.startswith(old + "/")
                             else t for t in pins])
                for row in changes:
                    update_meta(con, encode, row)
                return dict(ok=True)
            if action in ("write", "remove", "photo"):
                i = data.get("id")
                if type(i) != int or not 0 <= i < 2**63:
                    return dict(error=400)
                if action == "photo":
                    row = con.execute(
                        "SELECT photo FROM journal WHERE id=?", (i,)
                    ).fetchone()
                    return (
                        dict(photo=decode(row[0]))
                        if row and row[0]
                        else dict(error=404)
                    )
                if i and not current(con, data):
                    return dict(error=409)
                if action == "remove":
                    action = "delete"
                else:
                    text, photo = data.get("text"), data.get("photo")
                    if (
                        not valid(data)
                        or not isinstance(text, str)
                        or not text.strip()
                        or len(text) > 1250000
                    ):
                        return dict(error=400)
                    if photo is not None and photo != "":
                        if (
                            not isinstance(photo, str)
                            or len(photo) > 950000
                            or not re.fullmatch(
                                "data:image/jpeg;base64,[a-zA-Z0-9+/]+=*", photo
                            )
                        ):
                            return dict(error=400)
                        try:
                            if not base64.b64decode(
                                photo[23:], validate=True
                            ).startswith(b"\xff\xd8"):
                                return dict(error=400)
                        except ValueError:
                            return dict(error=400)
                    creating = not i
                    if creating:
                        uid = data.get("uid")
                        if not isinstance(uid, str) or not re.fullmatch(
                            "[a-f0-9]{32}", uid
                        ):
                            return dict(error=400)
                        cur = con.execute(
                            "INSERT OR IGNORE INTO notes(uid,body) VALUES(?,?)",
                            (uid, encode(text)),
                        )
                        if not cur.rowcount:
                            return dict(ok=True, duplicate=True)
                        i = data["id"] = cur.lastrowid
                    else:
                        con.execute(
                            "UPDATE notes SET body=? WHERE id=?", (encode(text), i)
                        )
                    update_meta(con, encode, data)
                    if photo is not None:
                        con.execute(
                            "UPDATE journal SET photo=? WHERE id=?",
                            (encode(photo) if photo else None, i),
                        )
                    if not creating:
                        con.execute(
                            "UPDATE journal SET changed=datetime('now','+8 hours') WHERE id=?",
                            (i,),
                        )
                    return dict(ok=True, id=i)
            if action == "list":
                rows = con.execute(
                    "SELECT id,body,created FROM notes WHERE body IS NOT NULL AND id<? ORDER BY id DESC LIMIT 21",
                    (data["before"],),
                ).fetchall()
                return dict(
                    items=[(i, decode(b), t) for i, b, t in rows[:20]],
                    older=rows[19][0] if len(rows) > 20 else None,
                )
            if action == "delete":
                con.execute("DELETE FROM note_meta WHERE note_id=?", (data["id"],))
                con.execute("DELETE FROM journal WHERE id=?", (data["id"],))
                con.execute("UPDATE notes SET body=NULL WHERE id=?", (data["id"],))
                return dict(ok=True)
            if action != "save":
                return dict(error=400)
            con.execute(
                "INSERT OR IGNORE INTO notes(uid,body) VALUES(?,?)",
                (data["uid"], encode(data["text"])),
            )
            return dict(ok=True, uid=data["uid"])
    finally:
        con.close()


if __name__ == "__main__":
    print(json.dumps(run(*json.load(sys.stdin.buffer))))

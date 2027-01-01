"""Run against an isolated encrypted store, never the application database."""

import base64
import sys
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
from cryptography.fernet import Fernet

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from quick_store import run


def test_stylesheet():
    app = Path(__file__).resolve().parents[1] / "app"
    html = (app / "templates/quick_notes.html").read_text(encoding="utf8")
    assert "<style" not in html.lower(), "Production CSP blocks embedded styles"
    assert 'href="/static/quick-journal.css?' in html
    css = (app / "static/quick-journal.css").read_text(encoding="utf8")
    assert "#journal #memo" in css and "#journal .q-tabs" in css


def test_journal():
    test_stylesheet()
    with TemporaryDirectory() as folder:
        db = Path(folder) / "test.sqlite"
        key = Fernet.generate_key().decode()

        def call(action, **kw):
            return run(db, key, action, kw)

        for i in range(52):
            call("save", uid=str(i), text="旧记录" + str(i))
        assert call("tag_pin", tag="项目/置顶", active=True)["pins"] == ["项目/置顶"]
        assert call("page", before=999)["pins"] == ["项目/置顶"]
        assert call("tag_pin", tag="项目/置顶", active=False)["pins"] == []
        page = call("page", before=2**63 - 1)
        assert len(page["items"]) == 50
        assert len(call("page", before=page["older"])["items"]) == 2
        item = dict(
            id=1,
            rev=0,
            star=True,
            tags=["项目/开发"],
            text="修改内容",
            photo="data:image/jpeg;base64,/9j/2Q==",
        )
        assert call("write", **item)["ok"]
        assert call("write", **item)["error"] == 409
        assert call("photo", id=1)["photo"] == item["photo"]
        assert call("classify", changes=[dict(item, rev=1), item])["error"] == 409
        assert call("page", before=2)["items"][0]["rev"] == 1
        assert call("classify", changes=[dict(item, rev=1)])["ok"]
        assert call("remove", id=1, rev=2)["ok"]
        call("save", uid="0", text="旧记录")
        assert not call("page", before=2)["items"]
        assert call("photo", id=1)["error"] == 404
        new = dict(item, id=0, uid="a" * 32)
        new_id = call("write", **new)["id"]
        assert new_id > 52
        assert call("write", **new)["duplicate"]
        assert call("list", before=new_id+1)["items"][0][1] == "修改内容"
        with sqlite3.connect(db) as con:
            assert con.execute("SELECT COUNT(*) FROM notes").fetchone()[0] == 53
        for secret in ("修改内容", "项目", "旧记录", "image/jpeg"):
            assert secret.encode() not in db.read_bytes()


def test_flomo():
    with TemporaryDirectory() as folder:
        db = Path(folder) / "journal.sqlite"
        key = Fernet.generate_key().decode()
        source = """<div class="memo" data-tags='["样例","样例/标签（甲）"]'>
          <div class="time">2021-01-02 15:04:05</div>
          <div class="content"><p>测试<strong>文字</strong></p><ol><li><p>第二行</p></li></ol></div>
          <div class="files"></div></div>"""
        payload = {"source": base64.b64encode(source.encode()).decode()}
        assert run(db,key,"flomo_preview",payload)["added"] == 0
        assert run(db,key,"flomo_import",payload)["verified"] == 1
        assert run(db,key,"flomo_import",payload)["skipped"] == 1
        item, = run(db,key,"page",{"before":100})["items"]
        assert item["text"] == "测试文字\n1. 第二行"
        assert item["created"] == "2021-01-02 15:04:05"
        assert item["tags"] == ["样例/标签（甲）"]
        assert "测试文字".encode() not in db.read_bytes()


if __name__ == "__main__":
    test_flomo()
    test_journal()
    print("journal OK")

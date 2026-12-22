"""Personal notes for the single-account workspace."""
from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import RedirectResponse

from . import config
from .db import connection_scope, db, execute_schema, now_iso
from .security import decrypt_secret, encrypt_secret, require_csrf
from .templating import Jinja2Templates
from .notes_seed import TITLE, BODY

router = APIRouter(prefix='/notes')
templates = Jinja2Templates(directory=config.ROOT / 'app' / 'templates')


def ensure_notes_schema(conn=None):
    with connection_scope(conn, immediate=True) as conn:
        execute_schema(conn, """CREATE TABLE IF NOT EXISTS personal_notes (
            id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL,
            body_enc TEXT NOT NULL, updated TEXT NOT NULL,
            revision INTEGER NOT NULL DEFAULT 1, archived INTEGER NOT NULL DEFAULT 0
        );""")
        if config.APP_ENCRYPTION_KEY and not conn.execute(
                'SELECT 1 FROM personal_notes LIMIT 1').fetchone():
            # Invalid optional encryption settings must not block other modules.
            # Never fall back to writing plaintext. Retry on the next startup.
            try:
                encrypted = encrypt_secret(BODY)
            except ValueError:
                import logging
                logging.getLogger(__name__).warning('Notes seed deferred: invalid encryption configuration')
                return
            conn.execute('INSERT INTO personal_notes(title,body_enc,updated) VALUES(?,?,?)',
                         (TITLE, encrypted, now_iso()))


def session(request):
    user = getattr(request.state, 'session', None)
    if not user:
        raise HTTPException(401, '请登录')
    return user


def render(request, mode, **data):
    return templates.TemplateResponse('notes.html', dict(
        request=request, csrf=session(request)['csrf_token'], mode=mode, **data
    ), headers={'Cache-Control': 'private, no-store'})


def blocks(body):
    """Recognize Markdown tables without rendering user HTML."""
    rows = []
    for line in [*body.splitlines(), '']:
        line = line.rstrip()
        if line.startswith('|') and line.endswith('|') and line.count('|') >= 3:
            cells = [cell.strip() for cell in line[1:-1].split('|')]
            if len(rows) == 1 and all(c.strip(':').startswith('---') and
                                      not c.strip(':-') for c in cells):
                continue
            rows.append(cells)
            continue
        if rows:
            yield rows
            rows = []
        if line:
            yield line


def read_note(note_id):
    with db() as conn:
        row = conn.execute('SELECT * FROM personal_notes WHERE id=?', (note_id,)).fetchone()
    if not row:
        raise HTTPException(404, '笔记不存在')
    return dict(row, body=decrypt_secret(row['body_enc']))


@router.get('')
def notes_list(request: Request, q: str = '', archived: bool = False):
    session(request)
    q = q.strip()
    with db() as conn:
        rows = conn.execute(
            'SELECT id,title,updated FROM personal_notes WHERE archived=? AND instr(lower(title),lower(?))>0 ORDER BY updated DESC,id DESC',
            (int(archived), q)).fetchall()
    return render(request, 'list', notes=rows, archived=archived, q=q)


@router.get('/new')
def notes_new(request: Request):
    return render(request, 'edit', note=None)


@router.get('/{note_id}')
def notes_read(request: Request, note_id: int, edit: bool = False):
    session(request)
    note = read_note(note_id)
    return render(request, 'edit' if edit and not note['archived'] else 'read', note=note, blocks=blocks(note['body']))


@router.post('/save')
def notes_save(request: Request, csrf: str = Form(''), title: str = Form(''),
               body: str = Form(''), note_id: int = Form(0), revision: int = Form(0),
               action: str = Form('save')):
    try:
        require_csrf(session(request), csrf)
    except ValueError:
        raise HTTPException(403, '请刷新页面后重试')
    with db(immediate=True) as conn:
        if action in ('archive', 'restore'):
            target = int(action == 'archive')
            changed = conn.execute(
                'UPDATE personal_notes SET archived=?,revision=revision+1 WHERE id=? AND revision=? AND archived=?',
                (target, note_id, revision, 1-target))
        elif action == 'save':
            title, body = title.strip(), body.strip()
            if not title or not body or len(title) > 200 or len(body) > 500000:
                raise HTTPException(400, '标题和正文不能为空，标题限 200 字，正文限 50 万字')
            values = (title, encrypt_secret(body), now_iso())
            if not note_id:
                created = conn.execute(
                    'INSERT INTO personal_notes(title,body_enc,updated) VALUES(?,?,?)', values)
                return RedirectResponse(f'/notes/{created.lastrowid}', 303)
            changed = conn.execute(
                'UPDATE personal_notes SET title=?,body_enc=?,updated=?,revision=revision+1 WHERE id=? AND revision=? AND archived=0',
                values + (note_id, revision))
        else:
            raise HTTPException(400, '未知操作')
        if not changed.rowcount:
            raise HTTPException(409, '笔记已变更，请返回保留草稿并重新打开最新版本')
    return RedirectResponse('/notes' if action == 'archive' else f'/notes/{note_id}', 303)

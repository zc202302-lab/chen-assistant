"""Personal notes for the single-account workspace."""
import base64
import hmac
import json
from pathlib import Path
import subprocess
import sys
from threading import BoundedSemaphore

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import RedirectResponse

from . import config
from .security import require_csrf
from .templating import Jinja2Templates

router = APIRouter(prefix='/notes')
templates = Jinja2Templates(directory=config.ROOT / 'app' / 'templates')


_slots = BoundedSemaphore(2)
_worker = Path(__file__).with_name('notes_worker.py')


def storage(op, **data):
    # Use only the notes-specific subkey. No session, app secrets or inherited
    # environment in the worker. An unavailable worker affects /notes alone.
    if not _slots.acquire(blocking=False):
        raise HTTPException(503, '笔记服务繁忙，请稍后重试')
    try:
        key = base64.b64decode(config.APP_ENCRYPTION_KEY, altchars=b'-_', validate=True)
        if len(key) != 32:
            raise ValueError('invalid encryption configuration')
        subkey = hmac.digest(key, b'chen-assistant/notes/v1', 'sha256')
        message = dict(path=str(config.DB_PATH.with_name(config.DB_PATH.name + '.notes.sqlite3')),
                       key=base64.urlsafe_b64encode(subkey).decode(), op=op, data=data)
        proc = subprocess.run(
            [sys.executable, '-E', '-s', '-B', str(_worker)], cwd=_worker.parent,
            input=json.dumps(message).encode(), capture_output=True, env={},
            check=True, timeout=6)
        result = json.loads(proc.stdout)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise HTTPException(503, '笔记暂不可用，请稍后重试') from exc
    finally:
        _slots.release()
    if 'error' in result:
        status = result['error']
        raise HTTPException(status, {404: '笔记不存在', 409: '笔记已变更，请返回保留草稿并重新打开最新版本'}.get(status, '未知操作'))
    return result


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


@router.get('')
def notes_list(request: Request, q: str = '', archived: bool = False):
    session(request)
    q = q.strip()
    rows = storage('list', archived=archived, q=q)['items']
    return render(request, 'list', notes=rows, archived=archived, q=q)


@router.get('/new')
def notes_new(request: Request):
    return render(request, 'edit', note=None)


@router.get('/{note_id}')
def notes_read(request: Request, note_id: int, edit: bool = False):
    session(request)
    note = storage('read', note_id=note_id)['note']
    return render(request, 'edit' if edit and not note['archived'] else 'read', note=note, blocks=blocks(note['body']))


@router.post('/save')
def notes_save(request: Request, csrf: str = Form(''), title: str = Form(''),
               body: str = Form(''), note_id: int = Form(0), revision: int = Form(0),
               action: str = Form('save')):
    try:
        require_csrf(session(request), csrf)
    except ValueError:
        raise HTTPException(403, '请刷新页面后重试')
    if action not in ('save', 'archive', 'restore'):
        raise HTTPException(400, '未知操作')
    title, body = title.strip(), body.strip()
    if action == 'save' and (not title or not body or len(title) > 200 or len(body) > 500000):
        raise HTTPException(400, '标题和正文不能为空，标题限 200 字，正文限 50 万字')
    note_id = storage(action, note_id=note_id, revision=revision, title=title, body=body)['id']
    return RedirectResponse('/notes' if action == 'archive' else f'/notes/{note_id}', 303)

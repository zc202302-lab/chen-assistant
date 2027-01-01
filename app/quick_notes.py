import base64
import hmac
import json
import subprocess
import sys
import re
from threading import BoundedSemaphore
from fastapi import APIRouter, Request, HTTPException
from fastapi.responses import RedirectResponse, JSONResponse
from starlette.concurrency import run_in_threadpool
from . import config
from .db import db
from .work_todos import desktop_token_authenticated, templates, _csrf

router = APIRouter()
slots = BoundedSemaphore(3)


def call(action, data):
    if not config.APP_ENCRYPTION_KEY or not slots.acquire(False):
        raise HTTPException(503)
    try:
        key = base64.urlsafe_b64encode(hmac.digest(config.APP_ENCRYPTION_KEY.encode(), b'quick-notes-v1','sha256')).decode()
        args = [str(config.DB_PATH)+'.quick.sqlite3',key,action,data]
        job = subprocess.run([sys.executable,'-I',str(config.ROOT/'app'/'quick_store.py')],
                             input=json.dumps(args).encode(), capture_output=True, timeout=45 if action.startswith("flomo_") else 6, check=True)
        result = json.loads(job.stdout)
        if 'error' in result:
            raise HTTPException(result['error'])
        return result
    except (OSError, subprocess.SubprocessError, ValueError):
        raise HTTPException(503)
    finally:
        slots.release()


@router.post('/api/quick-notes')
@desktop_token_authenticated
async def quick_sync(request: Request):
    with db() as conn:
        row = conn.execute("SELECT value FROM app_meta WHERE key=?", ('number_inbox_desktop_token_v1',)).fetchone()
        if not row or not row['value']:
            raise HTTPException(401)
        expected = hmac.digest(row['value'].encode(), b'quick-note-upload-v1', 'sha256').hex()
        if not hmac.compare_digest(request.headers.get('authorization','').encode(), ('Bearer '+expected).encode()):
            raise HTTPException(401)
    body = bytearray()
    async for part in request.stream():
        body.extend(part)
        if len(body)>1250000:
            raise HTTPException(413)
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        raise HTTPException(400)
    if not isinstance(data,dict) or not re.fullmatch('[0-9a-f]{32}',str(data.get('uid'))) or not isinstance(data.get('uid'),str) or not isinstance(data.get('text'),str) or not data['text'].strip():
        raise HTTPException(400)
    result = await run_in_threadpool(call,'save',data)
    return JSONResponse(result,headers={'Cache-Control':'no-store'})


@router.get("/quick-notes")
def quick_list(request: Request, before: int = 9223372036854775807):
    result = dict(before=min(max(before, 1), 9223372036854775807))
    return templates.TemplateResponse(
        request,
        "quick_notes.html",
        dict(request=request, csrf=request.state.session["csrf_token"], **result),
        headers={"Cache-Control": "no-store"},
    )


@router.post("/quick-notes")
async def quick_library(request: Request):
    _csrf(request,request.headers.get("x-csrf-token"))
    body = bytearray()
    async for part in request.stream():
        body.extend(part)
        if len(body) > (16000000 if request.headers.get("x-flomo") else 2500000):
            raise HTTPException(413)
    mode = request.headers.get("x-flomo")
    if mode in ("preview", "import"):
        result = await run_in_threadpool(call, "flomo_"+mode, {"source":base64.b64encode(body).decode()})
        return JSONResponse(result, headers={"Cache-Control":"no-store"})
    data = parse_journal_body(body)
    action = data.get("action")

    if action not in ("page", "write", "photo", "remove", "classify", "tag_pin"):
        raise HTTPException(400)
    result = await run_in_threadpool(call, action, data)
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


@router.post('/quick-notes/{note_id}/delete')
async def quick_delete(request: Request, note_id: int):
    form = await request.form()
    _csrf(request,form.get('csrf'))
    if not 0 < note_id < 2**63:
        raise HTTPException(400)
    await run_in_threadpool(call,'delete',dict(id=note_id))
    return RedirectResponse('/quick-notes',303)

def parse_journal_body(body):
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        raise HTTPException(400)
    if not isinstance(data, dict):
        raise HTTPException(400)
    return data

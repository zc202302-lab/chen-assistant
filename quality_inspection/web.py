"""Isolated website and outbound-only execution-computer protocol."""
import asyncio
import csv
import hashlib
import hmac
import io
import json
import math
import os
import secrets
import shutil
import time
import uuid
import zipfile
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .store import Store, digest
from .engine.report_text import judgment_reason

PREFIX='/quality-inspection'
VERSION='0.1.1'
HERE=Path(__file__).resolve().parent


def create_app(root=None):
    store=Store(root)

    @asynccontextmanager
    async def lifespan(app):
        stop=asyncio.Event()
        async def schedule_loop():
            while not stop.is_set():
                try:dispatch_schedules(store)
                except Exception:pass  # This service cannot stop the main website.
                try:await asyncio.wait_for(stop.wait(),timeout=15)
                except asyncio.TimeoutError:pass
        worker=asyncio.create_task(schedule_loop())
        yield
        stop.set();await worker

    app=FastAPI(title='推诿质检',version=VERSION,lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)
    app.state.store=store
    templates=Jinja2Templates(directory=HERE/'templates')
    templates.env.filters['judgment_reason']=judgment_reason
    app.mount(PREFIX+'/assets',StaticFiles(directory=HERE/'static'),name='qi-assets')

    def page(request,name,**data):
        return templates.TemplateResponse(request=request,name=name,context={'prefix':PREFIX,'version':VERSION,
            'csrf':getattr(request.state,'session',{}).get('csrf',''),'settings':store.settings(),**data})

    def redirect(path=''):return RedirectResponse(PREFIX+path,status_code=303)

    def csrf(request,value):
        expected=getattr(request.state,'session',{}).get('csrf','')
        if not expected or not isinstance(value,str) or not hmac.compare_digest(expected,value):raise HTTPException(403,'操作校验失败，请刷新页面。')

    async def form(request):
        data=await request.form(max_files=0,max_fields=100,max_part_size=256*1024)
        csrf(request,data.get('csrf',''));return data

    async def body(request,limit=4*1024*1024):
        data=bytearray()
        async for chunk in request.stream():
            if len(data)+len(chunk)>limit:raise HTTPException(413,'提交材料过大。')
            data.extend(chunk)
        try:return json.loads(data)
        except ValueError:raise HTTPException(400,'请求格式无效。') from None

    def device(request):
        auth=request.headers.get('authorization','')
        result=store.device(auth[7:]) if auth.startswith('Bearer ') else None
        if not result:raise HTTPException(401,'执行电脑连接凭证无效。')
        return result

    @app.middleware('http')
    async def independent_auth(request,call_next):
        path=request.url.path
        if request.method=='POST' and path not in (PREFIX+'/agent/audio',) and int(request.headers.get('content-length','0') or 0)>5*1024*1024:
            return JSONResponse({'detail':'提交过大'},status_code=413)
        public=path.startswith(PREFIX+'/assets/') or path.startswith(PREFIX+'/agent/') or path in (PREFIX+'/login',PREFIX+'/setup',PREFIX+'/health')
        session=store.session(request.cookies.get('qi_session'))
        if not public and not session:return redirect('/login')
        request.state.session=session or {}
        response=await call_next(request)
        response.headers.update({'Cache-Control':'no-store','X-Content-Type-Options':'nosniff','Referrer-Policy':'no-referrer',
            'Content-Security-Policy':"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; media-src 'self'; frame-ancestors 'none'; form-action 'self'; base-uri 'self'"})
        return response

    @app.exception_handler(ValueError)
    async def invalid(request,error):
        if request.url.path.startswith(PREFIX+'/agent/'):
            return JSONResponse({'detail':str(error)},status_code=400)
        response=page(request,'message.html',message=str(error),status='操作未完成')
        response.status_code=400
        return response

    @app.get(PREFIX+'/health')
    def health():return {'ok':True,'module':'quality-inspection','version':VERSION}

    @app.get(PREFIX+'/login')
    def login_page(request:Request):return page(request,'login.html',setup=not bool(store.meta('owner')),error='')

    @app.post(PREFIX+'/setup')
    async def setup(request:Request):
        data=await request.form(max_files=0,max_fields=5,max_part_size=4096)
        try:store.setup(str(data.get('code','')),str(data.get('username','')),str(data.get('password','')))
        except ValueError as error:return page(request,'login.html',setup=not bool(store.meta('owner')),error=str(error))
        return redirect('/login')

    @app.post(PREFIX+'/login')
    async def login(request:Request):
        data=await request.form(max_files=0,max_fields=5,max_part_size=4096)
        token=store.login(str(data.get('username','')),str(data.get('password','')),request.client.host if request.client else 'unknown')
        if not token:return page(request,'login.html',setup=False,error='账号密码错误或尝试过于频繁，请稍后再试。')
        response=redirect()
        response.set_cookie('qi_session',token,httponly=True,secure=os.getenv('QI_SECURE_COOKIE','1')!='0',samesite='strict',path=PREFIX,max_age=86400*14)
        return response

    @app.post(PREFIX+'/logout')
    async def logout(request:Request):
        await form(request)
        with store.db() as db:db.execute('DELETE FROM sessions WHERE token=?',(digest(request.cookies.get('qi_session','')),))
        response=redirect('/login');response.delete_cookie('qi_session',path=PREFIX);return response

    @app.get(PREFIX)
    @app.get(PREFIX+'/')
    def home(request:Request):
        with store.db() as db:
            jobs=[dict(row) for row in db.execute('SELECT j.*,d.name device_name FROM jobs j JOIN devices d ON j.device_id=d.id ORDER BY created DESC LIMIT 100')]
            devices=[dict(row) for row in db.execute('SELECT id,name,seen,enabled FROM devices ORDER BY name')]
            schedules=[dict(row) for row in db.execute('SELECT * FROM schedules ORDER BY name')]
        return page(request,'tasks.html',tab='tasks',jobs=jobs,devices=devices,schedules=schedules,
                    schema=store.meta('filter_schema',{}),today=(datetime.now(timezone(timedelta(hours=8)))-timedelta(days=1)).date().isoformat(),now=time.time())

    @app.post(PREFIX+'/tasks')
    async def create_task(request:Request):
        data=await form(request);payload=make_payload(data,store)
        store.enqueue(data.get('device_id',''),'inspect',payload)
        return redirect()

    @app.post(PREFIX+'/tasks/filters')
    async def filters(request:Request):
        data=await form(request);store.enqueue(data.get('device_id',''),'filters',{});return redirect()

    @app.post(PREFIX+'/tasks/{job_id}/stop')
    async def stop(request:Request,job_id:str):
        await form(request)
        with store.db() as db:db.execute("UPDATE jobs SET cancel=1,status=CASE WHEN status='queued' THEN 'cancelled' ELSE status END WHERE id=? AND status IN ('queued','running')",(job_id,))
        return redirect()

    @app.post(PREFIX+'/tasks/{job_id}/retry')
    async def retry(request:Request,job_id:str):
        await form(request)
        with store.db() as db:row=db.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone()
        if not row or row['status'] in ('queued','running'):raise ValueError('该任务仍在运行或已不存在。')
        store.enqueue(row['device_id'],row['kind'],json.loads(row['payload']));return redirect()

    @app.post(PREFIX+'/schedules')
    async def schedule(request:Request):
        data=await form(request);payload=make_payload(data,store)
        hour,minute=map(int,str(data.get('time','')).split(':'))
        if not 0<=hour<24 or not 0<=minute<60:raise ValueError('时间无效。')
        payload['relative_yesterday']=True
        with store.db() as db:
            if not db.execute('SELECT 1 FROM devices WHERE id=? AND enabled=1',(data.get('device_id',''),)).fetchone():raise ValueError('执行电脑无效。')
            db.execute('INSERT INTO schedules(id,device_id,name,hour,minute,payload) VALUES(?,?,?,?,?,?)',
                (uuid.uuid4().hex,data['device_id'],str(data.get('name','每日质检'))[:80],hour,minute,json.dumps(payload,ensure_ascii=False)))
        return redirect()

    @app.post(PREFIX+'/schedules/{identity}/delete')
    async def schedule_delete(request:Request,identity:str):
        await form(request)
        with store.db() as db:db.execute('DELETE FROM schedules WHERE id=?',(identity,))
        return redirect()

    @app.get(PREFIX+'/settings')
    def settings(request:Request):return page(request,'settings.html',tab='settings')

    @app.post(PREFIX+'/settings')
    async def save_settings(request:Request):
        data=await form(request);saved,key,password=store.save_settings(data)
        secret={'api_key':str(data.get('api_key','')).strip() or key,'platform_password':str(data.get('platform_password','')) or password}
        saved['secret']=store.encrypt(secret);store.set_meta('settings',saved)
        return redirect('/settings?saved=1')

    @app.get(PREFIX+'/devices')
    def devices(request:Request):
        with store.db() as db:rows=[dict(row) for row in db.execute('SELECT id,name,seen,enabled FROM devices ORDER BY name')]
        return page(request,'devices.html',tab='devices',devices=rows,token=None,now=time.time())

    @app.post(PREFIX+'/devices')
    async def add_device(request:Request):
        data=await form(request);identity,token=store.create_device(str(data.get('name','')))
        with store.db() as db:rows=[dict(row) for row in db.execute('SELECT id,name,seen,enabled FROM devices ORDER BY name')]
        return page(request,'devices.html',tab='devices',devices=rows,token=token,now=time.time())

    @app.get(PREFIX+'/devices/installer')
    def agent_installer():
        path=store.root/'exports'/(uuid.uuid4().hex+'.zip')
        with zipfile.ZipFile(path,'w',zipfile.ZIP_DEFLATED) as archive:
            sources=[HERE/'__init__.py',HERE/'agent.py',HERE/'agent-requirements.txt',*HERE.glob('*.cmd'),*HERE.glob('engine/*.py')]
            for source in sources:archive.write(source,'quality_inspection/'+source.relative_to(HERE).as_posix())
        from starlette.background import BackgroundTask
        return FileResponse(path,media_type='application/zip',filename='推诿质检执行端.zip',background=BackgroundTask(path.unlink,missing_ok=True))

    @app.post(PREFIX+'/devices/{identity}/disable')
    async def disable_device(request:Request,identity:str):
        await form(request)
        with store.db() as db:
            db.execute('UPDATE devices SET enabled=0 WHERE id=?',(identity,))
            db.execute("UPDATE jobs SET cancel=1,status='cancelled' WHERE device_id=? AND status IN ('queued','running')",(identity,))
        return redirect('/devices')

    @app.get(PREFIX+'/rules')
    def rules(request:Request):
        with store.db() as db:rows=[dict(row) for row in db.execute('SELECT * FROM rules ORDER BY updated DESC')]
        return page(request,'rules.html',tab='rules',rules=rows,prefill='',record_id='')

    @app.post(PREFIX+'/rules')
    async def save_rule(request:Request):
        data=await form(request);name=str(data.get('name','')).strip();text=str(data.get('text','')).strip()
        if not name or not text or len(text)>20000:raise ValueError('请填写规则名称和适当长度的判断标准。')
        identity=str(data.get('id','')) or uuid.uuid4().hex
        with store.db() as db:
            db.execute('INSERT INTO rules VALUES(?,?,?,1,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name,text=excluded.text,version=rules.version+1,enabled=excluded.enabled,updated=excluded.updated',
                (identity,name,text,1 if data.get('enabled') else 0,time.time()))
        return redirect('/rules')

    @app.post(PREFIX+'/rules/{identity}/delete')
    async def delete_rule(request:Request,identity:str):
        await form(request)
        with store.db() as db:db.execute('DELETE FROM rules WHERE id=?',(identity,))
        return redirect('/rules')

    @app.get(PREFIX+'/results')
    def results(request:Request,q:str='',decision:str='',number:int=1):
        number=max(1,number);where=[];values=[]
        if q:where.append('instr(metadata,?)>0');values.append(q)
        if decision:where.append("json_extract(report,'$.decision')=?");values.append(decision)
        condition=' WHERE '+' AND '.join(where) if where else ''
        with store.db() as db:
            total=db.execute('SELECT count(*) FROM records'+condition,values).fetchone()[0]
            # Never load every transcript just to render the result index on a 2GB server.
            rows=[decode_record(row) for row in db.execute("SELECT id,metadata,report,review,audio_ready,'{}' AS transcript FROM records"+condition+' ORDER BY rowid DESC LIMIT 100 OFFSET ?',(*values,(number-1)*100))]
        return page(request,'results.html',tab='results',rows=rows,q=q,decision=decision,number=number,pages=max(1,(total+99)//100),total=total)

    def get_record(identity):
        with store.db() as db:row=db.execute('SELECT * FROM records WHERE id=?',(identity,)).fetchone()
        if not row:raise HTTPException(404,'记录不存在。')
        return decode_record(row)

    @app.get(PREFIX+'/results/{identity}')
    def detail(request:Request,identity:str):
        record=get_record(identity)
        return page(request,'record.html',tab='results',record=record,dialogue=dialogue_turns(record['transcript'].get('segments',[])))

    @app.get(PREFIX+'/results/{identity}/audio')
    def audio(identity:str):
        record=get_record(identity);path=store.record_dir(identity)/'original.wav'
        if not record['audio_ready'] or not path.is_file():raise HTTPException(404,'该条原声尚未上传完成。')
        return FileResponse(path,media_type='audio/wav')

    @app.post(PREFIX+'/results/{identity}/review')
    async def review(request:Request,identity:str):
        data=await form(request);get_record(identity)
        decision=data.get('decision','待复核')
        if decision not in ('待复核','确认推诿','确认非推诿','需补充材料'):raise ValueError('复核结论无效。')
        with store.db() as db:db.execute('UPDATE records SET review=? WHERE id=?',(json.dumps({'decision':decision,'note':str(data.get('note',''))[:10000],'time':time.time()},ensure_ascii=False),identity))
        return redirect('/results/'+identity)

    @app.post(PREFIX+'/results/{identity}/rule')
    async def learn(request:Request,identity:str):
        data=await form(request);record=get_record(identity)
        text=record['review'].get('note') if data.get('origin')=='human' else record['report'].get('rule_reason','')
        if not text:raise ValueError('请先填写复核原因或完成模型分析。')
        return page(request,'rules.html',tab='rules',rules=[],prefill=text,record_id=identity)

    @app.post(PREFIX+'/results/{identity}/reanalyze')
    async def reanalyze(request:Request,identity:str):
        await form(request);record=get_record(identity)
        with store.db() as db:
            job=db.execute('SELECT device_id FROM jobs WHERE id=?',(record['job_id'],)).fetchone()
            rules={r['id']:{'name':r['name'],'text':r['text'],'version':r['version']} for r in db.execute('SELECT * FROM rules WHERE enabled=1')}
        store.enqueue(job['device_id'],'reanalyze',{'source_job':record['job_id'],'source_key':record['source_key'],'rules':rules})
        return redirect()

    @app.post(PREFIX+'/results/delete')
    async def delete_results(request:Request):
        data=await form(request)
        if data.get('confirm')!='DELETE':raise ValueError('请明确确认删除质检的全部材料。')
        identities=data.getlist('ids')
        if not identities or len(identities)>2000:raise ValueError('请选择需要删除的结果。')
        records=[get_record(identity) for identity in identities]
        names={r['metadata'].get('record') for r in records}
        with store.db() as db:
            db.execute('BEGIN IMMEDIATE')
            matches=[decode_record(row) for row in db.execute('SELECT * FROM records') if json.loads(row['metadata']).get('record') in names]
            for row in matches:
                job=db.execute('SELECT status FROM jobs WHERE id=?',(row['job_id'],)).fetchone()
                if job and job['status'] in ('queued','running'):raise ValueError('相关任务仍在运行，请停止或完成后删除。')
            paths=[store.record_dir(row['id']) for row in matches]
            for path in paths:
                if path.exists() and any(p.is_symlink() for p in path.rglob('*')):raise ValueError('材料目录含链接，已停止删除。')
            for row,path in zip(matches,paths):
                if path.exists():shutil.rmtree(path)
                db.execute('DELETE FROM records WHERE id=?',(row['id'],))
            device_ids={row['device_id'] for row in db.execute('SELECT DISTINCT device_id FROM jobs WHERE id IN (%s)' % ','.join('?' for _ in {r['job_id'] for r in matches}),tuple({r['job_id'] for r in matches}))} if matches else set()
            for device_id in device_ids:
                db.execute('INSERT INTO jobs(id,device_id,kind,status,payload,created) VALUES(?,?,?,?,?,?)',
                    (uuid.uuid4().hex,device_id,'delete','queued',json.dumps({'records':sorted(names)},ensure_ascii=False),time.time()))
        return redirect('/results')

    @app.get(PREFIX+'/results/{identity}/export')
    def export(identity:str):
        record=get_record(identity);path=store.root/'exports'/(uuid.uuid4().hex+'.zip')
        with zipfile.ZipFile(path,'w',zipfile.ZIP_DEFLATED) as archive:
            for key,name in [('metadata','记录信息.json'),('report','分析报告.json'),('transcript','平台转录.json'),('review','人工复核.json')]:
                archive.writestr(name,json.dumps(record[key],ensure_ascii=False,indent=2))
            audio_path=store.record_dir(identity)/'original.wav'
            if record['audio_ready'] and audio_path.is_file():archive.write(audio_path,'复核录音.wav')
        from starlette.background import BackgroundTask
        return FileResponse(path,media_type='application/zip',filename='质检复核材料.zip',background=BackgroundTask(path.unlink,missing_ok=True))

    @app.get(PREFIX+'/agent/claim')
    def claim(request:Request):
        worker=device(request);job=store.claim(worker['id']);return {'ok':True,'job':job}

    @app.post(PREFIX+'/agent/jobs/{job_id}/heartbeat')
    async def heartbeat(request:Request,job_id:str):
        worker=device(request);data=await body(request)
        with store.db() as db:
            job=store.leased(db,job_id,worker['id'],data.get('lease'))
            db.execute('UPDATE jobs SET lease_until=?,message=? WHERE id=?',(time.time()+90,str(data.get('message',''))[:500],job_id))
            db.execute('UPDATE devices SET seen=? WHERE id=?',(time.time(),worker['id']))
        return {'ok':True,'cancel':bool(job['cancel'])}

    @app.post(PREFIX+'/agent/jobs/{job_id}/complete')
    async def complete(request:Request,job_id:str):
        worker=device(request);data=await body(request)
        status=data.get('status')
        if status not in ('done','failed','cancelled'):raise ValueError('任务结束状态无效。')
        with store.db() as db:
            store.leased(db,job_id,worker['id'],data.get('lease'))
            result=data.get('result',{})
            db.execute('UPDATE jobs SET status=?,message=?,result=? WHERE id=?',(status,str(data.get('message',''))[:1000],json.dumps(result,ensure_ascii=False),job_id))
        if status=='done' and isinstance(result.get('filter_schema'),dict):store.set_meta('filter_schema',result['filter_schema'])
        return {'ok':True}

    @app.post(PREFIX+'/agent/jobs/{job_id}/records')
    async def upload_record(request:Request,job_id:str):
        worker=device(request);data=await body(request)
        for key in ('metadata','report','transcript'):
            if not isinstance(data.get(key),dict):raise ValueError('质检材料格式无效。')
        metadata=data['metadata']
        if not metadata.get('record') or not isinstance(data.get('source_key'),str) or len(data['source_key'])>256:raise ValueError('缺少质检编号或服务标识。')
        size=int(data.get('audio_size',0));sha=data.get('audio_sha')
        if size<0 or size>200*1024*1024 or (size and (not isinstance(sha,str) or len(sha)!=64)):raise ValueError('录音文件校验信息无效。')
        with store.db() as db:
            db.execute('BEGIN IMMEDIATE');store.leased(db,job_id,worker['id'],data.get('lease'))
            old=db.execute('SELECT id,audio_sha,audio_ready FROM records WHERE job_id=? AND source_key=?',(job_id,data['source_key'])).fetchone()
            identity=old['id'] if old else uuid.uuid4().hex
            if old and old['audio_ready'] and old['audio_sha']!=sha:raise ValueError('同一服务已完成上传的原声发生变化，请重新建立任务。')
            db.execute('INSERT INTO records(id,job_id,source_key,metadata,report,transcript,audio_sha,audio_size) VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(job_id,source_key) DO UPDATE SET metadata=excluded.metadata,report=excluded.report,transcript=excluded.transcript,audio_ready=CASE WHEN records.audio_sha IS excluded.audio_sha THEN records.audio_ready ELSE 0 END,audio_sha=excluded.audio_sha,audio_size=excluded.audio_size',
                       (identity,job_id,data['source_key'],json.dumps(metadata,ensure_ascii=False),json.dumps(data['report'],ensure_ascii=False),json.dumps(data['transcript'],ensure_ascii=False),sha,size))
        return {'ok':True,'id':identity,'audio_ready':bool(old and old['audio_ready'] and old['audio_sha']==sha)}

    @app.put(PREFIX+'/agent/audio')
    async def upload_audio(request:Request):
        worker=device(request);identity=request.headers.get('x-record-id','');job_id=request.headers.get('x-job-id','');lease=request.headers.get('x-job-lease','')
        with store.db() as db:
            store.leased(db,job_id,worker['id'],lease)
            row=db.execute('SELECT * FROM records WHERE id=? AND job_id=?',(identity,job_id)).fetchone()
        if not row or not row['audio_size']:raise ValueError('录音任务不存在。')
        folder=store.record_dir(identity);folder.mkdir(parents=True,exist_ok=True)
        temporary=folder/(uuid.uuid4().hex+'.part');hasher=hashlib.sha256();size=0
        try:
            with temporary.open('xb') as stream:
                async for chunk in request.stream():
                    size+=len(chunk)
                    if size>row['audio_size']:raise HTTPException(413,'录音大小不符。')
                    hasher.update(chunk);stream.write(chunk)
            if size!=row['audio_size'] or not hmac.compare_digest(hasher.hexdigest(),row['audio_sha']):raise ValueError('录音内容校验未通过。')
            with store.db() as db:
                store.leased(db,job_id,worker['id'],lease)
                temporary.replace(folder/'original.wav')
                db.execute('UPDATE records SET audio_ready=1 WHERE id=?',(identity,))
        finally:temporary.unlink(missing_ok=True)
        return {'ok':True}

    return app


def decode_record(row):
    result=dict(row)
    for key in ('metadata','report','transcript','review'):result[key]=json.loads(result[key])
    return result


def make_payload(data,store):
    filters={'recordDate':[str(data.get('start_date','')),str(data.get('end_date',''))],'keyword':str(data.get('keyword',''))[:200]}
    # IDs are copied from the platform schema; values retain their original JSON types.
    schema=store.meta('filter_schema',{})
    for key in ('deptCodes','jobId','ruleClassId','checkRuleIds','deviceTypeList','deptTypeIds','deptLevelIds'):
        selected=data.getlist(key) if hasattr(data,'getlist') else data.get(key,[])
        if isinstance(selected,str):selected=[selected]
        options=schema.get('fields',{}).get(key,{}).get('options',[])
        mapping={json.dumps(o['value'],ensure_ascii=False):o['value'] for o in options}
        if any(value not in mapping for value in selected):raise ValueError('筛选选项已变化，请先同步平台筛选选项。')
        values=[mapping[v] for v in selected]
        if key=='deptCodes':
            labels={json.dumps(o['value'],ensure_ascii=False):o['label'] for o in options}
            filters[key]=[{'deptCode':mapping[v],'deptName':labels[v]} for v in selected]
        elif key=='deptTypeIds':filters['deptTypeIdsList']={'values':values,'logic':'any'}
        else:filters[key]=values if schema.get('fields',{}).get(key,{}).get('multiple',key=='checkRuleIds') else (values[0] if values else None)
    begin=datetime.fromisoformat(filters['recordDate'][0]).date();end=datetime.fromisoformat(filters['recordDate'][1]).date()
    if end<begin:raise ValueError('结束日期不能早于开始日期。')
    before=float(data.get('before',10));after=float(data.get('after',10))
    if not all(math.isfinite(x) and x>=0 for x in (before,after)) or before+after<=0:raise ValueError('触发前后时间须为非负数且合计大于0。')
    with store.db() as db:rules={r['id']:{'name':r['name'],'text':r['text'],'version':r['version']} for r in db.execute('SELECT * FROM rules WHERE enabled=1')}
    selected_rules=data.getlist('checkRuleIds') if hasattr(data,'getlist') else data.get('checkRuleIds',[])
    focus=[o['label'] for o in schema.get('fields',{}).get('checkRuleIds',{}).get('options',[]) if json.dumps(o['value'],ensure_ascii=False) in selected_rules]
    return {'filters':filters,'before':before,'after':after,'max_records':1 if data.get('trial') else None,'rules':rules,'focus_rules':focus}


def dispatch_schedules(store,now=None):
    now=now or datetime.now(timezone(timedelta(hours=8)))
    day=now.date().isoformat()
    with store.db() as db:
        db.execute('BEGIN IMMEDIATE')
        for row in db.execute('SELECT * FROM schedules WHERE enabled=1').fetchall():
            if row['last_day']==day or (now.hour,now.minute)<(row['hour'],row['minute']):continue
            if db.execute("SELECT 1 FROM jobs WHERE device_id=? AND status IN ('queued','running')",(row['device_id'],)).fetchone():continue
            payload=json.loads(row['payload']);yesterday=(now-timedelta(days=1)).date().isoformat()
            payload['filters']['recordDate']=[yesterday,yesterday]
            db.execute('INSERT INTO jobs(id,device_id,kind,status,payload,created) VALUES(?,?,?,?,?,?)',
                (uuid.uuid4().hex,row['device_id'],'inspect','queued',json.dumps(payload,ensure_ascii=False),time.time()))
            db.execute('UPDATE schedules SET last_day=? WHERE id=?',(day,row['id']))


def dialogue_turns(segments):
    turns=[]
    for item in segments:
        speaker=item.get('speaker') or '说话人待确认'
        role='营业员' if speaker.startswith('营业员') else '客户' if speaker.startswith('客户') else speaker
        if turns and speaker!='说话人待确认' and turns[-1]['speaker']==speaker:turns[-1]['items'].append(item)
        else:turns.append({'speaker':speaker,'role':role,'time':item.get('platform_time',''),'items':[item]})
    return turns

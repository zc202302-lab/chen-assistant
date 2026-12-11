"""Dedicated Windows execution agent; receives tasks over outbound HTTPS only."""
import argparse
import hashlib
import json
import os
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit


def data_root():
    root=Path(os.environ.get('QI_AGENT_DATA_ROOT') or Path(os.environ.get('LOCALAPPDATA',Path.home()))/'ChenQualityInspection')
    root=root.resolve();root.mkdir(parents=True,exist_ok=True)
    os.environ['QI_AGENT_DATA_ROOT']=str(root)
    return root


def load_engine():
    root=data_root()
    sys.path.insert(0,str(Path(__file__).resolve().parent/'engine'))
    import analysis_backend,platform_login,batch_inspection,platform_filters
    return root,analysis_backend,platform_login,batch_inspection,platform_filters


def valid_server(value):
    location=urlsplit(value.strip())
    if location.scheme!='https' or not location.netloc or location.username or location.password or location.query or location.fragment or location.path not in ('','/','/quality-inspection','/quality-inspection/'):
        raise ValueError('请填写晨的助手网站的 HTTPS 地址，不含账号或查询参数。')
    return 'https://'+location.netloc+'/quality-inspection'


def configure():
    import tkinter as tk
    from tkinter import ttk,messagebox
    root,backend,*_=load_engine();path=root/'connection.json'
    old=json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
    window=tk.Tk();window.title('推诿质检执行端连接');window.geometry('560x260')
    box=ttk.Frame(window,padding=22);box.pack(fill='both',expand=True)
    url=tk.StringVar(value=old.get('url','https://assistant.ziboxiaozhushou.cn'));token=tk.StringVar()
    for label,var in [('网站地址',url),('执行电脑连接码',token)]:
        ttk.Label(box,text=label).pack(anchor='w');ttk.Entry(box,textvariable=var,show='*' if var is token else '',width=65).pack(fill='x',pady=(4,12))
    def save():
        try:
            address=valid_server(url.get())
            secret=token.get().strip() or (backend.protect(old['token'],True) if old.get('url')==address and old.get('token') else '')
            if not secret:raise ValueError('请从网站“执行电脑”复制连接码。')
            from audit import write_json
            write_json(path,{'url':address,'token':backend.protect(secret)})
            token.set('');window.destroy()
        except ValueError:messagebox.showerror('未保存','请检查 HTTPS 网站地址和连接码；更换网站时必须重新填写连接码。',parent=window)
    ttk.Button(box,text='保存连接',command=save).pack(anchor='e');window.mainloop()


class Agent:
    def __init__(self):
        self.root,self.backend,self.login,self.workflow,self.filters=load_engine()
        path=self.root/'connection.json'
        if not path.exists():raise ValueError('请先运行执行端“连接设置”。')
        config=json.loads(path.read_text(encoding='utf-8'));self.url=valid_server(config['url']);self.token=self.backend.protect(config['token'],True)
        self.cancel=threading.Event();self.message='';self.job=None

    def request(self,path,data=None,method=None,headers=None,content=None):
        import httpx
        with httpx.Client(timeout=httpx.Timeout(120,connect=15),follow_redirects=False,trust_env=False) as client:
            response=client.request(method or ('POST' if data is not None else 'GET'),self.url+'/agent/'+path,
                json=data,content=content,headers={'Authorization':'Bearer '+self.token,**(headers or {})})
            if response.status_code in (401,403):self.cancel.set()
            if response.status_code!=200:raise RuntimeError('质检网站通信失败，请检查连接码、网络或任务状态。')
            return response.json()

    def beat(self,stop):
        while not stop.is_set():
            try:
                answer=self.request('jobs/'+self.job['id']+'/heartbeat',{'lease':self.job['lease'],'message':self.message})
                if answer.get('cancel'):self.cancel.set()
            except Exception:pass  # Persist outputs and retry transmission; never report success early.
            stop.wait(15)

    def settings(self,data):
        provider=data.get('provider','deepseek')
        if provider not in self.backend.PROVIDERS:raise ValueError('网站模型设置无效。')
        base,default=self.backend.PROVIDERS[provider]
        self.backend.save_settings(provider,base,data.get('model') or default,data.get('api_key',''),mode=data.get('mode') or ('off' if provider=='deepseek' else 'max'),
            output_tokens=int(data.get('output_tokens',0)),timeout_seconds=int(data.get('timeout_seconds',600)))
        if data.get('platform_username') and data.get('platform_password'):
            self.login.save_account(data['platform_username'],data['platform_password'],True)

    def publish(self,row):
        if row.get('status') not in ('已分析','失败','待核对'):return
        folder=self.root/'outbox'/self.job['id'];folder.mkdir(parents=True,exist_ok=True)
        identity=hashlib.sha256(json.dumps([row.get(k) for k in ('record','number','start','end','issue')],ensure_ascii=False).encode()).hexdigest()
        from audit import write_json
        write_json(folder/(identity+'.json'),row)
        try:self.upload(row)
        except Exception:self.message='结果已保存到执行电脑，等待上传重试。'

    def upload(self,row):
        task=Path(row['report']).parent if row.get('report') else None
        if task and not task.resolve().is_relative_to(self.root):raise ValueError('结果目录不属于质检执行端。')
        report=json.loads((task/'分析报告.json').read_text(encoding='utf-8')) if task and (task/'分析报告.json').exists() else {'decision':'处理失败','summary':row.get('error','材料提取未完成')}
        transcript=json.loads((task/'平台转录.json').read_text(encoding='utf-8')) if task and (task/'平台转录.json').exists() else {'segments':[]}
        audio=task/'复核录音.wav' if task else None
        metadata={k:row[k] for k in ('record','number','start','end','hits','record_metadata','status','error','service_start','service_end') if k in row}
        metadata['audio']={k:v for k,v in row.get('audio',{}).items() if k!='path'}
        size=audio.stat().st_size if audio and audio.is_file() else 0
        sha=None
        if size:
            with audio.open('rb') as stream:sha=hashlib.file_digest(stream,'sha256').hexdigest()
        source=json.dumps([row.get(k) for k in ('record','number','start','end','issue')],ensure_ascii=False)
        answer=self.request('jobs/'+self.job['id']+'/records',{'lease':self.job['lease'],'source_key':source,'metadata':metadata,'report':report,'transcript':transcript,'audio_size':size,'audio_sha':sha})
        if size and not answer.get('audio_ready'):
            with audio.open('rb') as stream:
                self.request('audio',method='PUT',headers={'X-Job-Id':self.job['id'],'X-Job-Lease':self.job['lease'],'X-Record-Id':answer['id'],'Content-Type':'audio/wav','Content-Length':str(size)},content=iter(lambda:stream.read(512*1024),b''))

    def flush(self):
        for path in (self.root/'outbox'/self.job['id']).glob('*.json'):
            self.upload(json.loads(path.read_text(encoding='utf-8')))

    def execute(self,page):
        from audit import write_json
        state=self.root/'jobs'/self.job['id']/'state.json';state.parent.mkdir(parents=True,exist_ok=True)
        if state.exists():
            saved=json.loads(state.read_text(encoding='utf-8'))
            if saved.get('execution_finished'):
                self.flush();return saved['status'],saved['message'],saved['result']
        if self.job['kind']=='delete':
            from result_store import delete_records
            delete_records(self.job['payload']['records'])
            targets=set(self.job['payload']['records'])
            for path in (self.root/'outbox').glob('*/*.json'):
                if json.loads(path.read_text(encoding='utf-8')).get('record') in targets:path.unlink()
            return 'done','网站及执行电脑的相关材料已删除。',{}
        if self.job['kind']!='filters':self.settings(self.job['settings'])
        elif self.job['settings'].get('platform_username') and self.job['settings'].get('platform_password'):
            self.login.save_account(self.job['settings']['platform_username'],self.job['settings']['platform_password'],True)
        payload=self.job['payload']
        if self.job['kind'] in ('inspect','filters'):
            self.workflow.Platform(page).wait_for_list(self.progress,self.cancel.is_set)
        if self.job['kind']=='filters':
            self.filters.refresh_dictionaries(page)
            result={'filter_schema':self.filters.read_filters(page)};status='done';message='平台筛选选项已同步。'
        elif self.job['kind']=='reanalyze':
            source=hashlib.sha256(payload['source_key'].encode()).hexdigest()
            original=self.root/'outbox'/payload['source_job']/(source+'.json')
            row=json.loads(original.read_text(encoding='utf-8'))
            folder=Path(row['report']).parent.resolve()
            if not folder.is_relative_to(self.root):raise ValueError('原分析材料目录无效。')
            transcript=json.loads((folder/'平台转录.json').read_text(encoding='utf-8'))
            from result_store import archive_analysis
            archive_analysis(folder)
            self.workflow.process_platform_text(transcript,folder/'处理状态.json',payload.get('rules') or None)
            row.update(status='已分析',error='');self.publish(row)
            result={'records':1,'failed_records':0};status='done';message='已按当前模型与规则重新分析，旧网站报告保留。'
        elif self.job['kind']=='inspect':
            self.filters.prepare_filters(page,payload['filters'])
            plan=self.workflow.run_batch(page=page,record=True,submit_query=True,query_filters=payload['filters'],rules=payload.get('rules') or None,
                max_records=payload.get('max_records'),before_minutes=payload['before'],after_minutes=payload['after'],focus_rules=payload.get('focus_rules') or self.workflow.FOCUS_RULES,
                progress=self.progress,publish=self.publish,wait=self.cancel.wait,cancelled=self.cancel.is_set,ensure_backend=self.backend.ensure_backend)
            failures=sum(bool(item.get('error')) or bool(item.get('unresolved')) or any(s.get('status')=='失败' for s in item.get('services',[])) for item in plan)
            result={'records':len(plan),'failed_records':failures};status='failed' if failures else 'done';message=f'检查 {len(plan)} 条质检记录，{failures} 条存在失败或未定位触发，请核查材料。'
        else:raise ValueError('执行端不支持此任务类型，请升级执行端。')
        write_json(state,{'execution_finished':True,'status':status,'message':message,'result':result})
        self.flush()
        return status,message,result

    def progress(self,message):self.message=str(message)[:500]

    def run(self):
        from playwright.sync_api import sync_playwright
        from contextlib import ExitStack
        # Lock is in this agent's private root, never the original client's lock.
        with self.workflow.inspection_connection_lock(),sync_playwright() as driver:
            browser=None;page=None
            try:
                while True:
                    try:
                        answer=self.request('claim');self.job=answer.get('job')
                        if not self.job:time.sleep(5);continue
                        self.cancel.clear();self.message='执行电脑已领取任务。';stop=threading.Event()
                        heartbeat=threading.Thread(target=self.beat,args=(stop,),daemon=True);heartbeat.start()
                        try:
                            if self.job['kind'] in ('inspect','filters'):
                                if browser is None or not browser.is_connected():
                                    browser=self.workflow.connect_inspection_browser(driver,self.progress,profile=self.root/'browser-profile');page=None
                                page=self.workflow.existing_inspection_page(browser,page,self.progress)
                            status,message,result=self.execute(page)
                            self.request('jobs/'+self.job['id']+'/complete',{'lease':self.job['lease'],'status':status,'message':message,'result':result})
                        except self.workflow.BatchCancelled:
                            self.request('jobs/'+self.job['id']+'/complete',{'lease':self.job['lease'],'status':'cancelled','message':'任务已停止，已取得的材料保留。','result':{}})
                        except Exception as error:
                            state=self.root/'jobs'/self.job['id']/'state.json'
                            if state.exists() and json.loads(state.read_text(encoding='utf-8')).get('execution_finished'):
                                # Keep the lease uncompleted: the same job is reclaimed and its
                                # durable outbox uploaded without repeating model analysis.
                                self.message='采集分析已保存，等待网络恢复后继续上传。'
                            else:
                                message=str(error)
                                for key in ('api_key','platform_password'):
                                    secret=self.job['settings'].get(key)
                                    if secret:message=message.replace(secret,'[已隐藏]')
                                self.request('jobs/'+self.job['id']+'/complete',{'lease':self.job['lease'],'status':'failed','message':message[:1000] or type(error).__name__,'result':{}})
                        finally:stop.set();heartbeat.join(timeout=20)
                    except Exception:time.sleep(15)
            finally:
                if browser:browser.close()


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--configure',action='store_true');args=parser.parse_args()
    if os.name!='nt':raise SystemExit('当前采集执行端使用 Windows；网站服务运行于 Linux。')
    if args.configure:configure()
    else:Agent().run()


if __name__=='__main__':main()

"""Local batches, immutable report revisions, and portable review exports."""
import csv
import json
import shutil
import uuid
import zipfile
from html import escape
from datetime import datetime
from pathlib import Path
from audit import write_json
from storage_paths import RESULTS
from report_text import judgment_reason

def deletion_plan(records, root=None):
    import re
    root=Path(root or RESULTS).resolve()
    records=set(records)
    if not records or any(not re.fullmatch(r'QA\d+',record) for record in records):
        raise ValueError('质检编号无效，未执行删除。')
    directories=[]
    indexes=[]
    for path in root.rglob('*'):
        if path.name in records and path.is_dir():
            resolved=path.resolve()
            if resolved==root or not resolved.is_relative_to(root) or path.is_symlink() or path.is_junction():
                raise ValueError('结果路径不在允许范围，未执行删除。')
            for child in path.rglob('*'):
                if child.is_symlink() or child.is_junction() or not child.resolve().is_relative_to(resolved):
                    raise ValueError('结果目录含外部链接，未执行删除。')
            directories.append(path)
        elif path.name in ('本次计划.json','待办队列.json') and path.is_file():
            if path.is_symlink() or not path.resolve().is_relative_to(root):raise ValueError('索引路径无效。')
            data=json.loads(path.read_text(encoding='utf-8'))
            if not isinstance(data,list):raise ValueError('结果索引格式无效，未执行删除。')
            filtered=[item for item in data if item.get('record') not in records]
            if len(filtered)!=len(data):indexes.append((path,filtered))
    directories=[path for path in directories if not any(other!=path and path.is_relative_to(other) for other in directories)]
    return {'records':sorted(records),'directories':directories,'indexes':indexes,
            'files':sum(sum(1 for child in folder.rglob('*') if child.is_file()) for folder in directories)}

def delete_records(records,root=None):
    plan=deletion_plan(records,root)
    # Validate every target before the first mutation; never follow paths from report JSON.
    for path in plan['directories']:shutil.rmtree(path)
    for path,data in plan['indexes']:
        if path.exists():write_json(path,data)
    return plan

def new_batch(settings,rules,root=None):
    identity=datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:6]
    folder=(Path(root) if root else RESULTS)/'批次'/identity
    from analysis_backend import load_settings,mode_options
    model=load_settings()
    write_json(folder/'批次.json',{'id':identity,'created':datetime.now().isoformat(timespec='seconds'),
               'query':settings,'rules_snapshot':rules,'model':{'provider':model['provider'],'model':model['model'],**mode_options(model)}})
    return folder

def tasks():
    rows=[]
    for path in RESULTS.rglob('任务.json'):
        if '分析历史' in path.parts:continue
        try:
            row=json.loads(path.read_text(encoding='utf-8'))
            if not isinstance(row,dict):continue
            row.setdefault('record',path.parent.parent.name)
            row.setdefault('status','待迁移')
            row.setdefault('number',0)
            row.setdefault('hits',[])
            row['report']=str(path.with_name('分析报告.json'))
            row['_task_path']=str(path)
            row.setdefault('batch_id','历史未分批')
            row['_review']=json.loads(path.with_name('人工核实.json').read_text(encoding='utf-8')) if path.with_name('人工核实.json').exists() else {}
            report=path.with_name('分析报告.json')
            row['_document']=json.loads(report.read_text(encoding='utf-8')) if row.get('status')=='已分析' and report.exists() else {}
            rows.append(row)
        except (ValueError,OSError,TypeError):continue
    # Record-level collection failures have no service task file. Keep them
    # visible alongside saved services after the client restarts.
    for path in (RESULTS/'批次').glob('*/本次计划.json'):
        try:
            for item in json.loads(path.read_text(encoding='utf-8')):
                pending=list(item.get('unresolved',[]))
                if item.get('error'):pending.append({'hit_index':'record','reason':item['error']})
                for issue in pending:
                    rows.append({'record':item['record'],'batch_id':path.parent.name,'issue':issue['hit_index'],
                                 'hits':[issue['time']] if issue.get('time') else [],
                                 'status':'待核对','error':issue['reason']})
        except (ValueError,OSError,KeyError,TypeError):continue
    return sorted(rows,key=lambda r:(r.get('batch_id',''),r.get('record',''),r.get('number',0)),reverse=True)

def archive_analysis(folder):
    folder=Path(folder)
    history=folder/'分析历史'/(datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:6])
    for name in ('任务.json','分析报告.json','人工核实.json'):
        source=folder/name
        if source.exists():
            history.mkdir(parents=True,exist_ok=True);shutil.copy2(source,history/name)
    return history

def review(row,decision,note=''):
    path=Path(row['_task_path']).with_name('人工核实.json')
    write_json(path,{'record':row['record'],'decision':decision,'note':note,'time':datetime.now().isoformat(timespec='seconds')})

def export_csv(rows,path):
    def safe(value):
        value=str(value)
        return "'"+value if value.startswith(('=','+','-','@','\t','\r')) else value
    with Path(path).open('w',encoding='utf-8-sig',newline='') as stream:
        writer=csv.writer(stream)
        writer.writerow(['批次','质检编号','客户服务','起止时间','触发时间','处理状态','模型建议','人工结论','人工备注','对话总结','失败原因'])
        for r in rows:
            writer.writerow([safe(x) for x in [r.get('batch_id',''),r['record'],r.get('number',''),r.get('start','')+'—'+r.get('end',''),
                '、'.join(r.get('hits',[])),r.get('status',''),r.get('decision',''),r.get('_review',{}).get('decision','待复核'),
                r.get('_review',{}).get('note',''),r.get('_document',{}).get('summary',''),r.get('error','')]])

def export_bundle(rows,path):
    with zipfile.ZipFile(path,'w',compression=zipfile.ZIP_DEFLATED) as package:
        manifest=[]
        links=[]
        for index,row in enumerate(rows,1):
            folder=Path(row['_task_path']).parent if row.get('_task_path') else None
            prefix=f'{index:04}/'
            missing=[]
            for name in ('任务.json','分析报告.json','平台转录.json','复核录音.wav','人工核实.json','音频校验.json'):
                file=folder/name if folder else None
                if file and file.is_file() and not file.is_symlink():package.write(file,prefix+name)
                elif name in ('分析报告.json','平台转录.json','复核录音.wav'):missing.append(name)
            manifest.append({'folder':prefix,'record':row['record'],'service':row.get('number'),'missing':missing})
            report=row.get('_document',{})
            body=f"<h1>客户服务复核报告</h1><p>质检编号：{escape(row['record'])}　服务：{row.get('number','')}</p>"
            body+=f"<p>模型建议：{escape(row.get('decision','未完成'))}　人工结论：{escape(row.get('_review',{}).get('decision','待复核'))}</p>"
            body+='<h2>对话总结</h2><p>'+escape(report.get('summary',row.get('error','未完成分析')))+'</p>'
            reason=judgment_reason(report.get('rule_reason',''))
            if reason:body+='<h2>判断依据</h2><p>'+escape(reason)+'</p>'
            body+='<h2>复核原声</h2>'+('<audio controls src="复核录音.wav"></audio>' if folder and (folder/'复核录音.wav').is_file() else '<p>缺少录音</p>')
            for trigger in report.get('trigger_analysis',[]):
                body+='<h2>触发词解释</h2>'
                for key,label in [('business','业务'),('meaning','具体含义'),('subject','主体'),('stated_reason','原因'),('clarity','明确程度')]:
                    body+='<p><b>'+label+'：</b>'+escape(trigger.get(key,'不清楚'))+'</p>'
                for evidence in trigger.get('evidence',[]):body+='<blockquote>'+escape(evidence.get('platform_time','')+' '+evidence.get('speaker','')+' '+evidence['text'])+'</blockquote>'
            transcript_file=folder/'平台转录.json' if folder else None
            if transcript_file and transcript_file.exists():
                body+='<h2>完整对话</h2>'
                transcript=json.loads(transcript_file.read_text(encoding='utf-8'))
                for segment in transcript.get('segments',[]):body+='<p><b>'+escape(segment.get('platform_time','')+' '+segment.get('speaker',''))+'</b><br>'+escape(segment['text'])+'</p>'
            page='<meta charset="utf-8"><style>body{max-width:960px;margin:30px auto;font:17px/1.8 sans-serif;padding:20px}blockquote{background:#f2f5f7;padding:15px}p{white-space:pre-wrap}</style>'+body
            package.writestr(prefix+'复核报告.html',page)
            links.append(f'<li><a href="{prefix}复核报告.html">{escape(row["record"])} · 服务{row.get("number","")}</a></li>')
        package.writestr('材料清单.json',json.dumps(manifest,ensure_ascii=False,indent=2))
        package.writestr('打开复核目录.html','<meta charset="utf-8"><h1>批量复核材料</h1><p>请先完整解压，再打开各客户报告听取原声。</p><ul>'+''.join(links)+'</ul>')

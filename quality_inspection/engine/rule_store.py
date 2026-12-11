"""Versioned business rules, reversible deletion, and immutable task snapshots."""
import copy
import json
from datetime import datetime, date
from pathlib import Path
from audit import write_json
from storage_paths import CONFIG

class RuleStore:
    def __init__(self,path=None):
        self.path=Path(path) if path else CONFIG/'rules'/'catalog.json'

    def read(self):
        return json.loads(self.path.read_text(encoding='utf-8')) if self.path.exists() else {}

    def save(self,rule):
        data=self.read()
        result=self.updated(data,rule)
        write_json(self.path,data)
        return result

    @staticmethod
    def updated(data,rule):
        rule=copy.deepcopy(rule)
        identity=str(rule.get('id','')).strip()
        if not identity or len(identity)>100:raise ValueError('请填写100字以内的规则编号。')
        for field in ('name','business','text','conditions','exceptions','source'):
            if not isinstance(rule.get(field,''),str):raise ValueError('规则字段必须是文字。')
            rule[field]=rule.get(field,'').strip()
        if not rule['name'] or not rule['text']:raise ValueError('规则名称和条款正文不能为空。')
        if rule.get('status','草稿') not in ('草稿','启用','停用','已删除'):raise ValueError('规则状态无效。')
        rule.setdefault('status','草稿')
        rule['effective']=str(rule.get('effective') or date.today().isoformat())
        date.fromisoformat(rule['effective'])
        if rule.get('status')=='启用' and not rule['source']:raise ValueError('启用规则前请填写正式依据来源。')
        history=copy.deepcopy(data.get(identity,[]))
        rule.update(id=identity,version=len(history)+1,updated=datetime.now().isoformat(timespec='seconds'))
        history.append(rule);data[identity]=history
        return rule

    def state(self,identity,status):
        current=copy.deepcopy(self.read()[identity][-1])
        current['status']=status
        return self.save(current)

    def import_rules(self,path):
        incoming=json.loads(Path(path).read_text(encoding='utf-8'))
        if isinstance(incoming,dict):
            converted=[]
            for key,value in incoming.items():
                if isinstance(value,str):converted.append({'id':key,'name':key,'text':value,'status':'草稿'})
                elif isinstance(value,dict):converted.append(dict(value,id=key))
                else:raise ValueError('规则内容须为文字或规则对象。')
            incoming=converted
        if not isinstance(incoming,list):raise ValueError('导入文件须为规则列表或“编号:条款”的对象。')
        data=self.read();identities=set()
        for rule in incoming:
            if not isinstance(rule,dict):raise ValueError('规则条目须为对象。')
            identity=str(rule.get('id','')).strip()
            if identity in identities:raise ValueError('导入文件有重复规则编号。')
            identities.add(identity)
            rule=dict(rule,status='草稿')  # Imports are reviewed before activation.
            self.updated(data,rule)
        write_json(self.path,data)
        return len(incoming)

    def snapshot(self):
        result={}
        for identity,history in self.read().items():
            rule=history[-1]
            if rule.get('status')!='启用' or rule['effective']>date.today().isoformat():continue
            result[identity]={k:rule[k] for k in ('name','business','text','conditions','exceptions','source','effective','version')}
        if len(json.dumps(result,ensure_ascii=False))>12000:
            raise ValueError('启用规则超过12000字符，请按本次业务停用不适用的规则后再分析。')
        return result or None

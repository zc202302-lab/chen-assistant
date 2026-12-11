"""Development browser acceptance against synthetic private data, no platform calls."""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

from quality_inspection.store import Store


def main():
    with tempfile.TemporaryDirectory(prefix='qi-browser-') as temporary:
        root=Path(temporary);store=Store(root)
        store.setup((root/'keys/setup-code').read_text(),'test-owner','test-only-password')
        device,_=store.create_device('测试电脑');job=store.enqueue(device,'inspect',{})
        store.set_meta('filter_schema',{'fields':{
            'deptCodes':{'multiple':True,'options':[{'value':100,'label':'淄博市 / 测试营业厅'},{'value':101,'label':'淄博市 / 张店区'}]},
            'jobId':{'multiple':False,'options':[{'value':1,'label':'坐席'},{'value':2,'label':'店长'}]},
            'ruleClassId':{'multiple':False,'options':[{'value':3,'label':'服务禁忌'}]},
            'checkRuleIds':{'multiple':True,'options':[{'value':10,'label':'业务办理推诿'},{'value':11,'label':'引导到10086'},*[{'value':i+20,'label':'其他规则'+str(i)} for i in range(100)]]},
            'deviceTypeList':{'multiple':True,'options':[{'value':'CMCC-P2V','label':'CMCC-P2V（P5V）'}]}}})
        identity='a'*32
        metadata={'record':'QA202612110001','number':3,'start':'10:00:00','end':'10:06:00','hits':['10:03:00'],
            'record_metadata':{'organization':'测试组织','store':'测试营业厅'}}
        transcript={'segments':[{'speaker':'客户','platform_time':'10:00:00','text':'我想咨询一下业务怎么办理。'},
            {'speaker':'营业员','platform_time':'10:00:05','text':'您稍等，我给您查一下。'},
            {'speaker':'营业员','platform_time':'10:00:08','text':'这里可以办理，我来帮您处理。'}]}
        with store.db() as db:
            db.execute("UPDATE jobs SET status='done' WHERE id=?",(job,))
            db.execute('INSERT INTO records(id,job_id,source_key,metadata,report,transcript) VALUES(?,?,?,?,?,?)',
                (identity,job,'service3',json.dumps(metadata),json.dumps({'decision':'倾向非推诿','summary':'客户咨询业务，员工主动协助办理。','rule_reason':'员工已提供解决方案并协助查询。'}),json.dumps(transcript)))
        env={**os.environ,'QI_DATA_ROOT':str(root),'QI_SECURE_COOKIE':'0','PYTHONUTF8':'1'}
        log=(root/'server.log').open('w')
        server=subprocess.Popen([sys.executable,'-m','uvicorn','quality_inspection.asgi:app','--host','127.0.0.1','--port','8128'],
            env=env,stdout=log,stderr=log,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        try:
            for _ in range(100):
                try:
                    if httpx.get('http://127.0.0.1:8128/quality-inspection/health').status_code==200:break
                except httpx.HTTPError:time.sleep(.1)
            with sync_playwright() as driver:
                browser=driver.chromium.launch(channel='chrome',headless=True)
                page=browser.new_page(viewport={'width':1440,'height':1000})
                errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
                page.goto('http://127.0.0.1:8128/quality-inspection/login')
                page.locator('[name=username]').fill('test-owner');page.locator('[name=password]').fill('test-only-password')
                page.get_by_role('button',name='登录',exact=True).click()
                page.get_by_text('新建质检任务 / 每日自动执行',exact=True).click()
                rules=page.locator('.filter-picker[data-name=checkRuleIds]')
                assert rules.locator('.picker-toggle').bounding_box()['height']==44
                rules.locator('.picker-toggle').click()
                panel=page.locator('.picker-panel:visible')
                panel.get_by_role('searchbox').fill('推诿')
                assert panel.get_by_role('option').filter(visible=True).count()==1
                panel.get_by_role('option',name='业务办理推诿',exact=True).click()
                panel.get_by_role('searchbox').fill('10086')
                panel.get_by_role('option',name='引导到10086',exact=True).click()
                panel.get_by_role('button',name='完成',exact=True).click()
                assert rules.locator('.picker-more').inner_text()=='+1'
                form=page.locator('form.task-form')
                assert form.evaluate("f=>new FormData(f).getAll('checkRuleIds')")==['10','11']
                assert form.evaluate("f=>new FormData(f).getAll('ruleClassId')")==[]
                jobs=page.locator('.filter-picker[data-name=jobId]')
                for name in ('坐席','店长'):
                    jobs.locator('.picker-toggle').click()
                    page.locator('.picker-panel:visible').get_by_role('option',name=name,exact=True).click()
                assert form.evaluate("f=>new FormData(f).getAll('jobId')")==['2']
                rules.locator('.picker-clear').click()
                assert form.evaluate("f=>new FormData(f).getAll('checkRuleIds')")==[]
                rules.locator('.picker-toggle').click()
                panel=page.locator('.picker-panel:visible')
                panel.get_by_role('searchbox').fill('不存在的选项')
                assert panel.locator('.picker-empty').is_visible()
                page.keyboard.press('Escape');assert page.locator('.picker-panel:visible').count()==0
                rules.locator('.picker-toggle').click()
                panel=page.locator('.picker-panel:visible')
                panel.get_by_role('option',name='业务办理推诿',exact=True).click()
                panel.get_by_role('option',name='引导到10086',exact=True).click()
                output=Path(os.environ.get('TEMP',temporary))/'qi-browser-preview';output.mkdir(exist_ok=True)
                page.screenshot(path=str(output/'filters-desktop.png'),full_page=True)
                page.set_viewport_size({'width':390,'height':844})
                assert page.evaluate('document.documentElement.scrollWidth<=window.innerWidth')
                box=panel.bounding_box();assert box['x']>=0 and box['x']+box['width']<=390
                page.screenshot(path=str(output/'filters-mobile.png'),full_page=True)
                page.keyboard.press('Escape');page.set_viewport_size({'width':1440,'height':1000})
                page.get_by_role('button',name='开始质检',exact=True).click()
                with store.db() as db:
                    saved=json.loads(db.execute("SELECT payload FROM jobs WHERE status='queued' ORDER BY created DESC LIMIT 1").fetchone()[0])
                assert saved['filters']['checkRuleIds']==[10,11]
                assert saved['filters']['jobId']==2
                page.get_by_role('link',name='质检结果',exact=True).click()
                page.get_by_role('link',name='QA202612110001').click()
                page.get_by_role('button',name='完整对话',exact=True).click()
                assert page.locator('.turn').count()==2
                assert page.locator('.sentence').count()==3
                output=Path(os.environ.get('TEMP',temporary))/'qi-browser-preview';output.mkdir(exist_ok=True)
                page.screenshot(path=str(output/'desktop.png'),full_page=True)
                page.set_viewport_size({'width':390,'height':844});page.screenshot(path=str(output/'mobile.png'),full_page=True)
                assert page.evaluate('document.documentElement.scrollWidth<=window.innerWidth'), 'Mobile page overflow'
                assert not errors,errors
                print('Browser acceptance passed; previews:',output)
                browser.close()
        finally:
            if os.name=='nt':subprocess.run(['taskkill','/PID',str(server.pid),'/T','/F'],capture_output=True)
            else:server.terminate()
            server.wait(timeout=10);log.close()


if __name__=='__main__':main()

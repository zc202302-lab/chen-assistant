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

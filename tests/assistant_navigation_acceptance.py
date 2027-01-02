"""Real desktop/mobile navigation, using isolated data and synthetic authentication."""
from pathlib import Path
import os
import socket
import sys
import tempfile
import threading
import time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fastapi import FastAPI,Request
from fastapi.staticfiles import StaticFiles
from app.templating import Jinja2Templates
from playwright.sync_api import sync_playwright, expect
import uvicorn

from journal_capture_checks import run_capture_checks
run_capture_checks()

ROOT=Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory() as tmp:
    app=FastAPI()
    app.state.cooking_library_enabled=True  # A stale setting must not restore the entry.
    templates=Jinja2Templates(directory=ROOT/'app/templates')
    @app.middleware('http')
    async def session(request,call_next):
        request.state.session={'csrf_token':'test-only'}
        response=await call_next(request)
        response.headers['Content-Security-Policy']="default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:"
        return response
    @app.get('/')
    def home(request:Request):
        return templates.TemplateResponse('base.html',{'request':request})
    # Same isolated origin as the shell, with a synthetic journal and no user files.
    journal_items=[dict(id=1, text="#项目/学习\n测试记录", tags=["项目/学习"], created="2026-01-02 08:00", rev=1, star=False)]
    writes=[]
    @app.get('/quick-notes')
    def journal(request:Request):
        if request.query_params.get("shortcuts")=="1":
            return templates.TemplateResponse('journal_shortcuts.html',{'request':request,'csrf':'test-only'})
        return templates.TemplateResponse('quick_notes.html',{'request':request,'csrf':'test-only','before':999})
    @app.post('/quick-notes')
    async def journal_data(request:Request):
        assert request.headers.get('x-csrf-token')=='test-only'
        body=await request.json()
        if body['action']=='shortcut_status':
            return {'enabled':False}
        if body['action']=='shortcut_issue':
            return {'enabled':True,'token':'qn_demo'}
        if body['action']=='page':
            return {'items':journal_items,'pins':[]}
        if body['action']=='write' and body['id']==1:
            journal_items[0].update(text=body['text'],tags=body['tags'])
            return {'ok':True}
        assert body['action']=='write' and body['id']==0
        writes.append(body['uid'])
        journal_items.insert(0,dict(body,id=len(journal_items)+1,created="2026-01-03 08:00",rev=1))
        return {'ok':True}
    @app.get('/sw.js')
    @app.get('/manifest.webmanifest')
    def pwa_static(request:Request):
        from fastapi.responses import FileResponse
        return FileResponse(ROOT/'app/static'/request.url.path[1:])
    app.mount('/static',StaticFiles(directory=ROOT/'app/static'))
    with socket.socket() as probe:
        probe.bind(('127.0.0.1',0));port=probe.getsockname()[1]
    server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=port,log_level='error'))
    thread=threading.Thread(target=server.run,daemon=True);thread.start()
    for _ in range(100):
        if server.started:break
        time.sleep(.05)
    assert server.started
    try:
        with sync_playwright() as playwright:
            browser=playwright.chromium.launch(headless=True)
            for width in [320,390,768,1440]:
                page=browser.new_page(viewport={'width':width,'height':900})
                page.goto(f'http://127.0.0.1:{port}/')
                nav=page.get_by_role('navigation',name='主区域导航',exact=True)
                assert nav.get_by_role('link').all_text_contents()==['首页','工作','资料']
                boxes=[nav.bounding_box(),page.locator('.topbar-actions').bounding_box(),page.locator('.topbar-left').bounding_box()]
                for box in boxes:
                    assert box and box['x']>=0 and box['x']+box['width']<=width+1,(width,boxes)
                menu=page.get_by_role('dialog',name='侧边导航')
                assert not menu.is_visible()
                page.get_by_role('button',name='打开侧边导航').click()
                assert menu.get_by_role('link',name='厨艺资料库').count()==0
                life=menu.get_by_role('link',name='生活',exact=True)
                assert life.is_visible() and life.get_attribute('href')=='/life'
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'),width
                page.close()
            setup=browser.new_page(viewport={'width':320,'height':760})
            setup.goto(f'http://127.0.0.1:{port}/quick-notes?shortcuts=1')
            setup.locator('#issue').click(timeout=6000)
            expect(setup.locator('#again')).to_be_visible()
            assert setup.locator('#auth').text_content()=='Bearer qn_demo'
            assert setup.locator('#endpoint').text_content().endswith('/api/quick-notes')
            assert setup.evaluate("document.documentElement.scrollWidth<=innerWidth")
            setup.close()
            ctx=browser.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True)
            page=ctx.new_page()
            page.set_default_timeout(10000)
            page.goto(f'http://127.0.0.1:{port}/quick-notes')
            page.wait_for_selector('#feed article')
            for width in [320,390,768]:
                page.set_viewport_size({'width':width,'height':844})
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'),width
                assert not page.locator('#directory').is_visible()
                assert not page.locator('.bar a[href="/"]').count()
                title=page.locator('#journal-title').bounding_box()
                assert abs(title['x']+title['width']/2-width/2)<2
                assert page.locator('#feed .journal-tag').inner_text()=='#项目/学习'
                page.tap('#drawer-open')
                page.wait_for_selector('#tag-list .tagname')
                row=page.locator('#tag-list .tagline').first
                assert row.locator('.tag-hash').inner_text()=='#'
                assert row.locator('button.branch').bounding_box()['x']>row.locator('.tagname').bounding_box()['x']
                page.evaluate("""() => {
                    const tags=document.querySelector('#tag-directory'), list=document.querySelector('#tag-list');
                    const extra=Array.from({length:32},()=>list.firstElementChild.cloneNode(true));
                    list.append(...extra);
                    try {
                        const box=tags.getBoundingClientRect();
                        if(box.top>160 || innerHeight-box.bottom>10 || tags.scrollHeight<=tags.clientHeight)
                            throw Error('Tag drawer space: '+JSON.stringify(box));
                        tags.scrollTop=tags.scrollHeight;
                        if(extra.at(-1).getBoundingClientRect().bottom>box.bottom+1) throw Error('Last tag clipped');
                    } finally { extra.forEach(el=>el.remove()); tags.scrollTop=0; }
                }""")
                page.tap('#journal-settings summary')
                assert page.locator('#theme').is_visible()
                assert page.locator('#journal-settings a').get_attribute('href')=='/quick-notes?shortcuts=1'
                page.tap('#drawer-close')
            page.tap('#search-open')
            page.fill('#query','不存在')
            assert page.locator('#feed article').count()==0
            page.tap('#search-back')
            page.wait_for_selector('#feed article')
            # Exercise actual touch delivery in addition to the native dblclick path.
            page.set_viewport_size({'width':390,'height':844})
            note=page.locator('#feed .body').first
            for preference in ['no-preference','reduce']:
                page.emulate_media(reduced_motion=preference)
                page.evaluate("""reduce => {
                    const line=document.querySelector('#feed .body .rich-line');
                    const card=line.closest('article');
                    const before=line.getBoundingClientRect();
                    card.ondblclick({target:line,clientX:before.left+3,clientY:before.top+4});
                    const editor=document.querySelector('#edit-editor');
                    const lift=editor.getAnimations().find(a=>a.id==='journal-lift');
                    if(document.activeElement.id!=='edit-memo')throw Error('focus delayed');
                    if(reduce){
                        if(lift)throw Error('motion preference ignored');
                    }else{
                        if(!lift)throw Error('missing note lift');
                        lift.pause();
                        const y=t=>{lift.currentTime=t;return editor.querySelector('.rich-line').getBoundingClientRect().top};
                        const start=y(0),mid=y(100),end=y(260);
                        if(Math.abs(start-before.top)>2||!(start>mid&&mid>end))throw Error(JSON.stringify({start,mid,end,before}));
                        lift.cancel();
                    }
                    document.querySelector('#edit-cancel').click();
                    const back=card.getAnimations().find(a=>a.id==='journal-return');
                    if(Boolean(back)===reduce)throw Error('unexpected return motion');
                    if(back){
                        back.pause();
                        back.currentTime=0;
                        const start=line.getBoundingClientRect().top;
                        back.currentTime=260;
                        if(start>=before.top||Math.abs(line.getBoundingClientRect().top-before.top)>2)
                            throw Error('incorrect return position');
                        back.cancel();
                    }
                    // Simulate browser scrolling during keyboard dismissal.
                    const feed=document.querySelector('#feed');
                    const top=feed.getBoundingClientRect().top;
                    const y=scrollY;
                    const space=document.createElement('div');
                    space.style.height='150vh';
                    document.querySelector('#journal').append(space);
                    window.scrollTo({top:y+90,behavior:'instant'});
                    if(scrollY===y||Math.abs(feed.getBoundingClientRect().top-top)>1)
                        throw Error(JSON.stringify({y,scrollY,top,after:feed.getBoundingClientRect().top,position:getComputedStyle(feed).position,height:document.documentElement.scrollHeight}));
                    window.dispatchEvent(new Event('pointerdown'));
                    if(scrollY!==y||feed.style.position||Math.abs(feed.getBoundingClientRect().top-top)>1)
                        throw Error('feed restoration failed');
                    space.remove();
                }""",preference=='reduce')
            page.emulate_media(reduced_motion='no-preference')
            note.tap()
            assert not page.locator('.focus-layer').count()
            note.tap()
            page.wait_for_selector('#edit-memo')
            assert page.evaluate("document.activeElement.id==='edit-memo'")
            page.keyboard.insert_text("立即输入")
            assert "立即输入" in page.locator('#edit-memo').inner_text()
            page.keyboard.press('Control+z')
            assert "立即输入" not in page.locator('#edit-memo').inner_text()
            page.tap('#edit-cancel')
            page.evaluate("""() => {
              const card=document.querySelector('#feed article');
              const body=card.querySelector('.body');
              const r=body.getBoundingClientRect();
              function tap(target,dx,move=0,stop='touchend'){
                function send(type,x){
                  const t=new Touch({identifier:1,target,clientX:r.left+x,clientY:r.top+10});
                  target.dispatchEvent(new TouchEvent(type,{bubbles:true,cancelable:true,
                    touches:type==='touchend'||type==='touchcancel'?[]:[t],changedTouches:[t]}));
                }
                send('touchstart',dx);
                if(move)send('touchmove',dx+move);
                send(stop,dx+move);
              }
              function pointer(id){
                for(const type of ['pointerdown','pointerup'])
                  body.dispatchEvent(new PointerEvent(type,{bubbles:true,cancelable:true,pointerType:'touch',
                    isPrimary:true,pointerId:id,clientX:r.left+40,clientY:r.top+10}));
              }
              function paired(id,release){
                const init={bubbles:true,cancelable:true,pointerType:'touch',isPrimary:true,
                  pointerId:id,clientX:r.left+40,clientY:r.top+10};
                const t=new Touch({...init,identifier:id,target:body});
                body.dispatchEvent(new PointerEvent('pointerdown',init));
                body.dispatchEvent(new TouchEvent('touchstart',{...init,touches:[t],changedTouches:[t]}));
                body.dispatchEvent(new PointerEvent('pointerup',init));
                if(document.querySelector('#edit-memo'))throw Error('focused before touchend');
                if(release==='click')body.dispatchEvent(new MouseEvent('click',{...init,detail:1}));
                else body.dispatchEvent(new TouchEvent('touchend',{...init,touches:[],changedTouches:[t]}));
              }
              for(const release of ['touchend','click']){
                paired(11,release);
                if(document.querySelector('#edit-memo'))throw Error('duplicate tap');
                paired(12,release);
                const field=document.querySelector('#edit-memo');
                if(!field||document.activeElement!==field||!field.contains(getSelection().anchorNode))
                  throw Error('editor did not receive synchronous focus from '+release);
                document.querySelector('#edit-cancel').click();
              }
              pointer(3);
              if(document.querySelector('#edit-memo'))throw Error('single pointer opened editor');
              pointer(4);
              const layer=document.querySelector('.focus-layer');
              if(!layer)throw Error('pointer fallback failed');
              layer.click();
              if(!layer.isConnected)throw Error('opening click dismissed editor');
              document.querySelector('#edit-cancel').click();
              tap(body,40);pointer(5);
              if(!document.querySelector('#edit-memo'))throw Error('mixed releases failed');
              document.querySelector('#edit-cancel').click();
              tap(body,40);tap(body,40,35);tap(body,40);
              if(document.querySelector('#edit-memo'))throw Error('drag opened editor');
              tap(body,40,0,'touchcancel');tap(body,40);
              if(document.querySelector('#edit-memo'))throw Error('cancel opened editor');
              tap(card.querySelector('button'),40);tap(body,40,4);
              if(document.querySelector('#edit-memo'))throw Error('button opened editor');
              tap(card,68,4);
              if(!document.querySelector('#edit-memo'))throw Error('small motion lost second tap');
            }""")
            page.tap('#edit-cancel')
            page.tap('#feed .actions')
            page.locator('#feed :popover-open button').first.click()
            page.wait_for_selector('#edit-memo')
            assert page.locator('.focus-layer').is_visible()
            assert not page.locator('#edit-labels').is_visible()
            assert page.locator('#edit-memo .journal-tag').inner_text()=='#项目/学习'
            page.set_viewport_size({'width':390,'height':420})
            expect(page.locator('#edit-save')).to_be_in_viewport(ratio=1)
            box=page.locator('#edit-editor').bounding_box()
            assert 0<=box['y']<=26 and box['height']>=390,box
            assert page.locator('#edit-memo').bounding_box()['height']>275
            assert page.locator('#edit-editor [title="圆点"] svg').is_visible()
            page.tap('#edit-expand')
            assert page.locator('#edit-expand').inner_text()=='缩小'
            page.tap('#edit-expand')
            page.tap('#edit-cancel')
            page.set_viewport_size({'width':390,'height':844})
            page.locator('#feed article .body').dblclick()
            page.wait_for_selector('.focus-layer #edit-memo')
            assert page.evaluate("document.activeElement.id==='edit-memo'")
            page.fill('#edit-memo','#学习')
            page.locator('#edit-suggest').get_by_text('项目/学习',exact=True).tap()
            assert page.evaluate("document.querySelector('#edit-memo').value")=='#项目/学习 '
            page.touchscreen.tap(80,6)
            assert page.locator('.focus-layer').is_visible()
            page.tap('#edit-cancel')
            assert not page.locator('.focus-layer').count()
            page.locator('#feed article .body').dblclick()
            page.wait_for_selector('#edit-memo')
            assert page.evaluate("document.querySelector('#edit-memo').value")=='#项目/学习 '
            page.fill('#edit-memo','#项目/学习\n修改成功\n## 小标题\n**加粗**')
            assert page.locator('#edit-memo strong').inner_text()=='加粗'
            assert '**' not in page.locator('#edit-memo').inner_text()
            page.tap('#edit-save')
            page.locator('#feed .body').filter(has_text='修改成功').wait_for()
            assert page.locator('#feed .body .note-h2').first.inner_text()=='小标题'
            assert page.locator('#feed .body strong').first.inner_text()=='加粗'
            assert not page.locator('#msg').is_visible()
            assert journal_items[0]['tags']==['项目/学习']
            page.tap('#memo')
            memo=page.locator('#memo')
            assert not page.locator('#editor .note-format').is_visible()
            page.tap('#editor .type-tools')
            assert page.locator('#editor .note-format').is_visible()
            page.tap('#editor .type-tools')
            page.tap('#editor [title="加粗"]')
            page.keyboard.insert_text('预设粗体')
            assert memo.locator('strong').inner_text()=='预设粗体'
            memo.press('Control+a')
            page.keyboard.insert_text('普通文字')
            memo.press('End')
            memo.press('Enter')
            assert memo.evaluate('e=>e.value')=='普通文字\n'
            assert not page.locator('#editor .note-format').is_visible()
            memo.fill('#学习')
            page.locator('#suggest').get_by_text('项目/学习',exact=True).tap()
            assert memo.evaluate('e=>e.value')=='#项目/学习 '
            assert page.locator('#editor [title="圆点"] svg').is_visible()
            memo.fill('1. 计划')
            memo.press('End')
            memo.press('Enter')
            assert memo.evaluate('e=>e.value')=='1. 计划\n2. '
            memo.press('Tab')
            assert memo.evaluate('e=>e.value').endswith('\n  2. ')
            memo.press('Enter')
            assert memo.evaluate('e=>e.value')=='1. 计划\n'
            memo.fill('1. 第一项')
            memo.press('End')
            memo.press('Enter')
            memo.press('Backspace')
            page.keyboard.insert_text('补充说明')
            assert memo.evaluate('e=>e.value')=='1. 第一项\n\t补充说明'
            assert memo.locator('.note-detail').inner_text().strip()=='补充说明'
            memo.press('Enter')
            page.tap('#editor [title="编号"]')
            page.keyboard.insert_text('第二项')
            assert memo.evaluate('e=>e.value')=='1. 第一项\n\t补充说明\n2. 第二项'
            memo.fill('标题')
            memo.press('Control+a')
            page.tap('#editor .type-tools')
            page.tap('#editor .note-format [title="一级标题"]')
            assert memo.evaluate('e=>e.value')=='# 标题'
            assert memo.inner_text().strip()=='标题'
            assert memo.locator('.note-h1').inner_text()=='标题'
            memo.press('Control+a')
            page.keyboard.insert_text('中文')
            memo.press('Control+a')
            memo.press('Control+b')
            assert memo.evaluate('e=>e.value')=='**中文**'
            assert memo.inner_text().strip()=='中文'
            assert memo.locator('strong').inner_text()=='中文'
            memo.press('Control+a')
            page.keyboard.insert_text('离线记录 #笔记')
            page.tap('#expand')
            page.tap('#expand')
            assert page.locator('#collapse').count()==0
            assert page.locator('#dock').bounding_box()['y']<=26
            page.touchscreen.tap(80,6)
            assert page.locator('#compose-actions').is_visible()
            page.tap('#new-fold')
            assert not page.locator('#compose-actions').is_visible()
            assert page.evaluate("document.activeElement.id !== 'memo'")
            assert memo.evaluate('e=>e.value')=='离线记录 #笔记'
            page.tap('#memo')
            page.evaluate("navigator.serviceWorker.register('/sw.js').then(()=>navigator.serviceWorker.ready).then(()=>true)")
            for _ in range(100):
                if page.evaluate("!!navigator.serviceWorker.controller"):
                    break
                time.sleep(.05)
            assert page.evaluate("!!navigator.serviceWorker.controller")
            ctx.set_offline(True)
            page.tap('#save')
            page.wait_for_selector('#queue')
            assert not writes
            page.reload()
            page.wait_for_selector('#offline-journal')
            page.fill('textarea','离线重开')
            page.tap('#store')
            page.get_by_text('待联网同步').wait_for()
            ctx.set_offline(False)
            page.wait_for_selector('#feed article:nth-child(3)')
            assert len(writes)==len(set(writes))==2
            page.reload()
            page.wait_for_selector('#feed article:nth-child(3)')
            assert len(writes)==2
            ctx.close()
            # Same note and editor, alternating actual point and fallback end.
            bench=browser.new_page(viewport={'width':390,'height':720},is_mobile=True,has_touch=True)
            for count in [4,100]:
                journal_items[:]=[dict(id=9,text='\n'.join(f'{i}. 记录当天的观察和思考，继续整理文字。' for i in range(1,count+1)),tags=[],created='2026-01-05 08:00',rev=1,star=False)]
                bench.goto(f'http://127.0.0.1:{port}/quick-notes')
                bench.wait_for_selector('#feed article .body .rich-line')
                result=bench.evaluate("""() => {
                  const card=document.querySelector('#feed article'),line=card.querySelector('.rich-line');
                  const times={point:[],end:[]};
                  for(let i=0;i<14;i++){
                    const kind=i%2?'end':'point';
                    line.scrollIntoView({block:'center'});
                    const r=line.getBoundingClientRect(),x=r.left+50,y=r.top+12;
                    const start=performance.now();
                    card.ondblclick({target:kind==='point'?line:card,clientX:x,clientY:y});
                    const area=document.querySelector('#edit-memo');
                    area.getBoundingClientRect();
                    const elapsed=performance.now()-start;
                    if(document.activeElement!==area)throw Error('focus lost');
                    const pos=area.selectionStart;
                    if(kind==='point' ? pos>=22 : pos!==area.value.length)throw Error('unexpected caret '+kind+' '+pos);
                    if(i>=2)times[kind].push(elapsed);
                    document.querySelector('#edit-cancel').click();
                  }
                  return times;
                }""")
                import statistics
                print('journal focus median ms',count,{k:round(statistics.median(v),2) for k,v in result.items()})
            bench.close()
            browser.close()
    finally:
        server.should_exit=True;thread.join(timeout=10)
print('assistant navigation 320/390/768/1440: original spaces remain, removed library absent')

"""Create a real manual recipe from the life entry, then edit/read/search/print it."""
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import urllib.request

from v162_number_inbox_contract import ROOT, init_db
from app.security import create_session
from app.v101_recipe_template_patch import ensure_v101_recipe_templates
from cryptography.fernet import Fernet


def main():
    init_db()
    ensure_v101_recipe_templates()
    token, _, _ = create_session()
    env = os.environ.copy()
    env['APP_ENCRYPTION_KEY'] = Fernet.generate_key().decode()
    base = 'http://127.0.0.1:8188'
    server = subprocess.Popen([sys.executable,'-m','uvicorn','app.main:app','--host','127.0.0.1','--port','8188'], cwd=ROOT, env=env)
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(base + '/health', timeout=1)
                break
            except OSError:
                time.sleep(.1)
        else:
            raise AssertionError('test server unavailable')
        from playwright.sync_api import sync_playwright, expect
        with sync_playwright() as p:
            browser = p.chromium.launch()
            context = browser.new_context(viewport={'width':1440,'height':1000})
            context.add_cookies([{'name':'session_token','value':token,'url':base}])
            page = context.new_page()
            errors = []
            page.on('pageerror', lambda e: errors.append(str(e)))
            page.goto(base + '/life', wait_until='networkidle')
            page.get_by_role('link', name='＋ 新建菜谱', exact=True).click()
            expect(page.get_by_role('heading', name='新建菜谱', exact=True)).to_be_visible()
            page.get_by_label('菜名', exact=True).fill('自建清汤鱼锅')
            page.get_by_label('分类', exact=True).fill('手写鱼类')
            page.get_by_label('标签', exact=True).fill('个人试做')
            page.get_by_label('标准原料总重量', exact=True).fill('1000')
            page.get_by_label('说明', exact=True).fill('自己的准备事项')
            page.get_by_role('button', name='创建并编辑配方', exact=True).click()
            expect(page).to_have_url(re.compile(r'/life/recipes/\d+/edit$'))
            rid = int(page.url.split('/')[-2])
            expect(page.get_by_role('heading', name='编辑标准配方', exact=True)).to_be_visible()
            for group, materials in [('原料',[('鲜鱼','1000','proportional')]),('腌肉',[('盐','6','fixed'),('白胡椒粉','0.3','proportional')])]:
                if group != '原料':
                    page.locator('[data-add-group]').click()
                    card = page.locator('[data-recipe-group]').last
                    card.get_by_label('环节名称', exact=True).fill(group)
                else:
                    card = page.locator('[data-raw-material-list]')
                for name, amount, mode in materials:
                    if group == '原料': page.locator('[data-add-raw]').click()
                    else: card.locator('[data-add-ingredient]').click()
                    row = card.locator('.recipe-material').last
                    row.get_by_label('原料名称', exact=True).fill(name)
                    row.get_by_label('用量', exact=True).fill(amount)
                    row.locator('summary').click()
                    row.locator('[name=ingredient_mode]').select_option(mode)
                    row.get_by_label('备注', exact=True).fill('保留备注 ' + name)
            card.evaluate("el => el.dataset.testStage = 'marinade'")
            card = page.locator('[data-test-stage=marinade]')
            # Move an existing material between independent lists without retyping.
            card.locator('.recipe-material').last.get_by_label('所属列表', exact=True).select_option(label='原料列表')
            expect(card.locator('.recipe-material')).to_have_count(1)
            moved = page.locator('[data-raw-material-list]').locator('.recipe-material').last
            expect(moved.get_by_label('备注', exact=True)).to_have_value('保留备注 白胡椒粉')
            moved.get_by_label('所属列表', exact=True).select_option(label='腌肉')
            expect(card.locator('.recipe-material')).to_have_count(2)
            # Rename and move an entire group without separating its materials.
            card.get_by_label('环节名称', exact=True).fill('腌制')
            page.locator('[data-add-group]').click()
            menu = page.locator('[data-section-links]')
            expect(menu.get_by_role('heading', name='制作环节')).to_be_visible()
            menu.get_by_text('1 · 腌制', exact=True).click()
            expect(menu.locator('button.group[aria-current=true]')).to_have_text('1 · 腌制')
            expect(card).to_be_visible()
            expect(page.locator('[data-raw-material-list]')).to_be_hidden()
            card.get_by_role('button', name='下移环节', exact=True).click()
            card.get_by_role('button', name='上移环节', exact=True).click()
            menu.get_by_text('2 · 环节 2', exact=True).click()
            page.locator('[data-recipe-group]').last.get_by_label('删除环节', exact=True).click()
            expect(page.locator('[data-recipe-group]').first.locator('.recipe-material')).to_have_count(2)
            page.locator('[data-add-group]').click()
            empty = page.locator('[data-recipe-group]').last
            empty.locator('[data-add-ingredient]').click()
            empty.get_by_label('删除原料', exact=True).click()
            empty.get_by_label('删除环节', exact=True).click()
            page.locator('[data-add-step]').click()
            page.get_by_label('步骤标题', exact=True).fill('准备原料')
            expect(menu.get_by_role('heading', name='制作步骤')).to_be_visible()
            expect(menu.locator('button.step[aria-current=true]')).to_contain_text('准备原料')
            page.get_by_label('方法原文', exact=True).fill('核对食材\n记录自己的操作过程')
            page.get_by_label('原理 / 备注原文', exact=True).fill('记录完成状态')
            page.get_by_role('button', name='保存菜谱', exact=True).click()
            expect(page).to_have_url(base + f'/life/recipes/{rid}')
            expect(page.get_by_role('heading', name='自建清汤鱼锅', exact=True)).to_be_visible()
            expect(page.locator('.v10-step-action').first).to_contain_text('记录自己的操作过程')
            page.get_by_label('鲜鱼重量', exact=True).fill('2000')
            expect(page.get_by_label('鲜鱼重量', exact=True)).to_have_value('2000')
            expect(page.locator('.v10-ingredient').filter(has_text='盐').locator('[data-scaled]')).to_have_text('6')
            expect(page.locator('[data-raw-weight-error]')).to_have_text('已保存')
            page.route('**/weights', lambda route: route.fulfill(status=503, body='offline'))
            page.get_by_label('鲜鱼重量', exact=True).fill('2100')
            expect(page.locator('[data-raw-weight-error]')).to_contain_text('保存失败')
            page.unroute('**/weights')
            page.get_by_label('鲜鱼重量', exact=True).fill('2000')
            expect(page.locator('[data-raw-weight-error]')).to_have_text('已保存')
            page.reload(wait_until='networkidle')
            expect(page.get_by_label('鲜鱼重量', exact=True)).to_have_value('2000.0')
            page.goto(base + f'/life/recipes/{rid}/edit', wait_until='networkidle')
            cards = page.locator('[data-recipe-group]')
            expect(cards).to_have_count(1)
            expect(page.locator('[data-raw-material-list] .recipe-material')).to_have_count(1)
            expect(cards.first.get_by_label('环节名称', exact=True)).to_have_value('腌制')
            expect(cards.first.locator('.recipe-material')).to_have_count(2)
            expect(cards.first.locator('[name=ingredient_note]').first).to_have_value('保留备注 盐')
            expect(cards.first.locator('[name=ingredient_mode]').first).to_have_value('fixed')
            page.goto(base + '/life/recipes', wait_until='networkidle')
            page.get_by_label('搜索菜谱', exact=True).fill('个人试做')
            page.get_by_role('button', name='筛选', exact=True).click()
            expect(page.locator('.v10-recipe-line')).to_have_count(1)
            expect(page.locator('.v10-recipe-line')).to_contain_text('手动创建')
            page.reload(wait_until='networkidle')
            expect(page.locator('.v10-recipe-line')).to_contain_text('自建清汤鱼锅')
            directory = ROOT / 'artifacts/recipe-creation'
            directory.mkdir(parents=True, exist_ok=True)
            for width in [1440,390]:
                page.set_viewport_size({'width':width,'height':1000})
                for label, path in [('list','/life/recipes'),('new','/life/recipes/new'),('edit',f'/life/recipes/{rid}/edit'),('detail',f'/life/recipes/{rid}')]:
                    page.goto(base + path, wait_until='networkidle')
                    page.evaluate('() => Promise.all(document.getAnimations().map(animation => animation.finished.catch(() => {})))')
                    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1'), (width, path)
                    if label == 'edit':
                        assert page.locator(".v10-sticky-save").evaluate("el => el.getBoundingClientRect().bottom <= innerHeight + 1")
                        # Main material inputs stay on one row even on the phone.
                        dimensions = page.locator('.recipe-material-main').first.locator('input').evaluate_all('(inputs) => inputs.map(input => {const r = input.getBoundingClientRect(); return {top:r.top,width:r.width};})')
                        assert max(d['top'] for d in dimensions) - min(d['top'] for d in dimensions) < 2, dimensions
                        assert all(d['width'] > 35 for d in dimensions), dimensions
                        assert page.locator('.v10-sticky-save').bounding_box()['height'] < 90
                        row = page.locator('.recipe-material').first
                        assert row.bounding_box()['height'] <= 54, row.bounding_box()
                        assert page.locator('.v10-sticky-save').bounding_box()['height'] <= 58
                        assert row.get_by_label('原料名称', exact=True).evaluate('el => parseFloat(getComputedStyle(el).fontSize)') >= 16
                        # The compact settings entry has its own hit target, next to delete.
                        summary = row.locator('summary')
                        assert summary.evaluate('el => {const r=el.getBoundingClientRect(); return el.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2));}')
                        summary.click()
                        expect(row.locator('details')).to_have_attribute('open', '')
                        expect(row.get_by_role('combobox', name='用量方式', exact=True)).to_be_visible()
                        summary.click()
                    page.screenshot(path=str(directory / f'{label}-{width}.png'), full_page=True)
            page.goto(base + f'/life/recipes/{rid}/versions', wait_until='networkidle')
            expect(page).to_have_url(base + f'/life/recipes/{rid}')
            expect(page.get_by_text('历史版本', exact=True)).to_have_count(0)
            print_page = context.new_page()
            print_page.on('pageerror', lambda e: errors.append(str(e)))
            print_page.goto(base + f'/life/recipes/{rid}/print', wait_until='networkidle')
            expect(print_page.get_by_role('article', name='自建清汤鱼锅 A4菜谱', exact=True)).to_be_visible()
            expect(print_page.get_by_text('记录自己的操作过程', exact=False).first).to_be_visible()
            assert not errors, errors
            page.goto(base + f'/life/recipes/{rid}/edit', wait_until='networkidle')
            page.locator('[data-add-raw]').click()
            raw_row = page.locator('[data-raw-material-list] .recipe-material').last
            raw_row.get_by_label('原料名称', exact=True).fill('另一种鱼')
            raw_row.get_by_label('用量', exact=True).fill('500')
            page.locator('[data-section-picker]').select_option(label='1 · 腌制')
            expect(raw_row).to_be_hidden()
            page.locator('[data-recipe-group]').first.locator('[data-add-ingredient]').click()
            water = page.locator('[data-recipe-group]').first.locator('.recipe-material').last
            water.get_by_label('原料名称', exact=True).fill('清水')
            water.get_by_label('用量', exact=True).fill('100')
            expect(page.locator('[name=base_amount]')).to_have_value('1500')
            page.get_by_role('button', name='保存菜谱', exact=True).click()
            expect(page.locator('[data-v10-recipe-detail]')).to_have_attribute('data-base-amount','1500.0')
            expect(page.locator('#v10TargetAmount')).to_have_count(0)
            page.get_by_label('鲜鱼重量', exact=True).fill('2200')
            page.get_by_label('另一种鱼重量', exact=True).fill('800')
            expect(page.get_by_label('另一种鱼重量', exact=True)).to_have_value('800')
            expect(page.locator('.v10-ingredient').filter(has_text='盐').locator('[data-scaled]')).to_have_text('6')
            print_link = page.locator('[data-recipe-print-link]')
            page.get_by_label('另一种鱼重量', exact=True).fill('')
            expect(print_link).to_have_attribute('aria-disabled', 'true')
            page.get_by_label('另一种鱼重量', exact=True).fill('800')
            expect(print_link).to_have_attribute('aria-disabled', 'false')
            expect(page.locator('.v10-ingredient').filter(has_text='清水').locator('[data-scaled]')).to_have_text('200')
            expect(page.locator('[data-raw-weight-error]')).to_have_text('已保存')
            page.goto(base + '/life/recipes', wait_until='networkidle')
            page.goto(base + f'/life/recipes/{rid}', wait_until='networkidle')
            expect(page.get_by_label('鲜鱼重量', exact=True)).to_have_value('2200.0')
            expect(page.get_by_label('另一种鱼重量', exact=True)).to_have_value('800.0')
            expect(page.locator('.v10-ingredient').filter(has_text='清水').locator('[data-scaled]')).to_have_text('200')
            assert 'amount=3000' in print_link.get_attribute('href')
            print_link.click()
            expect(page).to_have_url(re.compile(r'/print\?amount=3000&raw='))
            raw_cells = page.locator('.excel-ingredient-row').first.locator('td')
            expect(raw_cells.nth(1)).to_have_text('2200g')
            expect(raw_cells.nth(3)).to_have_text('800g')
            assert 'amount=3000.0' in page.locator('[data-recipe-pdf-download]').get_attribute('href')
            browser.close()
    finally:
        server.terminate()
        server.wait(timeout=10)
    print('manual recipe browser passed: life/new/edit/ingredients/steps/scale/search/reload/versions/print and desktop/mobile geometry')


if __name__ == '__main__':
    main()

"""Encrypted platform credentials and one bounded login attempt on the trusted origin."""
import json
import re
from time import monotonic
from urllib.parse import urlsplit

from analysis_backend import protect
from audit import write_json
from storage_paths import CONFIG, LOGS

SETTINGS = CONFIG / 'platform-login.json'


def is_login_page(page):
    location = urlsplit(page.url)
    route = location.fragment.split('?', 1)[0] if location.fragment.startswith('/') else location.path
    if re.search(r'/entry/(?:scanLogin|login)/?$', route, re.I):return True
    return bool(page.locator('input[placeholder*="密码"]:visible, input[type=password]:visible').count()
                and page.get_by_placeholder(re.compile('请输入(?:账户名|帐户名|账号|用户名|账户|帐户)')).filter(visible=True).count())


def load_account():
    if not SETTINGS.is_file():return {'enabled':False, 'username':'', 'password':''}
    try:
        data = json.loads(SETTINGS.read_text(encoding='utf-8'))
        account = json.loads(protect(data['protected_account'], True))
        return {'enabled':bool(data.get('enabled')), **account}
    except (OSError, ValueError, KeyError, TypeError):
        raise ValueError('平台账号配置无法读取，请在「登录设置」重新填写账号密码。') from None


def save_account(username, password, enabled):
    username = username.strip()
    if not password and SETTINGS.exists():
        try:old = load_account()
        except ValueError:old = {}
        if old.get('username') == username:password = old.get('password', '')
    if not username or not password:
        raise ValueError('请填写平台账号和密码；更换账号时必须重新填写密码。')
    encrypted = protect(json.dumps({'username':username,'password':password}, ensure_ascii=False))
    write_json(SETTINGS, {'enabled':bool(enabled), 'protected_account':encrypted})


def attempt_login(page, origin_url, progress=lambda _:None, cancelled=lambda:False):
    """Never retry passwords or transmit credentials to another origin."""
    account = load_account()
    if not account.get('enabled'):return False
    trusted = urlsplit(origin_url)
    def check_origin():
        current = urlsplit(page.url)
        if current.scheme != 'https' or current.netloc != trusted.netloc:
            raise RuntimeError('自动登录已停止：页面不是指定质检平台的 HTTPS 地址。')
    check_origin()
    if cancelled():return False
    stage = 'locate_password'
    diagnostic = {}
    def record(status):
        try:write_json(LOGS/'platform-login-status.json', {'stage':stage,'status':status,**diagnostic})
        except OSError:pass
    try:
        record('running')
        password = page.locator('input[placeholder*="密码"]:visible, input[type=password]:visible').first
        if not password.is_visible() and page.get_by_text('登录过期，请重新登录', exact=True).filter(visible=True).count():
            page.goto('https://' + trusted.netloc + '/', wait_until='domcontentloaded', timeout=30000)
            check_origin()
        if not password.is_visible():
            switch = page.get_by_text('账号密码登录', exact=True).filter(visible=True)
            if switch.count():switch.first.click(timeout=5000)
        password.wait_for(state='visible', timeout=10000)
        diagnostic['password_input_type'] = password.get_attribute('type')
        stage = 'locate_username';record('running')
        user = page.get_by_placeholder(re.compile('请输入(?:账户名|帐户名|账号|用户名|账户|帐户)')).filter(visible=True)
        if user.count() != 1:
            raise RuntimeError('账号输入框无法唯一定位')
        challenge = page.locator('input[placeholder*="验证码"]:visible, input[placeholder*="校验码"]:visible')
        if challenge.count():
            raise RuntimeError('verification_required')
        check_origin()
        stage = 'fill_username';record('running')
        diagnostic['username_readonly_before_focus'] = user.get_attribute('readonly') is not None
        diagnostic['username_enabled'] = user.is_enabled()
        user.click(timeout=5000)
        diagnostic['username_editable_after_focus'] = user.is_editable()
        record('running')
        user.fill(account['username'], timeout=5000)
        check_origin()
        stage = 'fill_password';record('running')
        password.click(timeout=5000)
        password.fill(account['password'], timeout=5000)
        stage = 'locate_submit';record('running')
        button = page.get_by_role('button', name='登录', exact=True).filter(visible=True)
        if not button.count():button = page.get_by_text('登录', exact=True).filter(visible=True)
        if button.count() != 1:raise RuntimeError('登录按钮无法唯一定位')
        check_origin()
        if cancelled():return False
        progress('正在自动登录质检平台…')
        stage = 'submit';record('running')
        button.click(timeout=5000)
        stage = 'wait_success';record('running')
        deadline = monotonic() + 30
        while monotonic() < deadline and not cancelled():
            check_origin()
            if not password.is_visible() and not is_login_page(page):
                progress('平台自动登录成功，正在进入质检列表。')
                record('success')
                return True
            if page.get_by_text(re.compile('密码错误|账号或密码|账户或密码|账户已锁|账号已锁|验证码错误')).filter(visible=True).count():
                raise RuntimeError('credentials_rejected')
            page.wait_for_timeout(250)
        if cancelled():return False
        raise RuntimeError('login_timeout')
    except Exception as error:
        record('failed')
        # Playwright errors can contain field values. Never expose their contents.
        reason = str(error)
        if reason == 'verification_required':
            raise RuntimeError('平台要求验证码，请在专用浏览器完成验证后再次连接；客户端不会自动重试密码。') from None
        if reason == 'credentials_rejected':
            raise RuntimeError('平台未接受账号密码，请检查登录设置；本次不再自动重试，避免账号锁定。') from None
        if cancelled():return False
        label={'locate_password':'定位密码框','locate_username':'定位账号框','fill_username':'填写账号','fill_password':'填写密码','locate_submit':'定位登录按钮','submit':'提交登录','wait_success':'等待登录成功'}[stage]
        raise RuntimeError(f'自动登录未完成（{label}），请检查登录页面、网络或额外验证。本次不再重试密码。') from None

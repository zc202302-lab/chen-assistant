"""Cloud API analysis transport for DeepSeek and GLM."""
import base64
import ctypes
import json
import os
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from storage_paths import CONFIG, LOGS
SETTINGS = CONFIG / 'analysis-backend.json'

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

class Blob(ctypes.Structure):
    _fields_ = [('size', ctypes.c_ulong), ('data', ctypes.POINTER(ctypes.c_ubyte))]

def protect(value, decrypt=False):
    raw = base64.b64decode(value) if decrypt else value.encode('utf-8')
    buffer = ctypes.create_string_buffer(raw)
    source = Blob(len(raw), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
    target = Blob()
    if decrypt:
        ok = ctypes.windll.crypt32.CryptUnprotectData(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target))
    else:
        ok = ctypes.windll.crypt32.CryptProtectData(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target))
    if not ok:
        raise ValueError('无法保存或读取 API 密钥，请在本机重新填写。')
    try:
        result = ctypes.string_at(target.data, target.size)
        return result.decode('utf-8') if decrypt else base64.b64encode(result).decode('ascii')
    finally:
        ctypes.windll.kernel32.LocalFree(target.data)

PROVIDERS = {'deepseek': ('https://api.deepseek.com', 'deepseek-flash'),
             'cmecloud': ('https://moma.cmecloud.cn/v1', 'glm-5.3')}
MODES={'deepseek':{'off':'普通回答','low':'思考 · 低','high':'思考 · 高','max':'思考 · 最高'},
       'cmecloud':{'low':'思考 · 低','high':'思考 · 高','max':'思考 · 最高'}}
MODE_DEFAULTS={'deepseek':'off','cmecloud':'max'}
MODE_FIELDS=('mode','output_tokens','timeout_seconds')

def mode_options(config):
    return {'mode':config.get('mode',MODE_DEFAULTS[config['provider']]),
            'output_tokens':config.get('output_tokens',8192 if config['provider']=='deepseek' else 0),
            'timeout_seconds':config.get('timeout_seconds',600)}

def mode_description(config):
    return MODES[config['provider']][mode_options(config)['mode']]

def apply_mode(payload,config):
    """One mode policy for both audit and rule-learning calls."""
    settings=mode_options(config)
    data=dict(payload)
    for field in ('max_tokens','max_completion_tokens','max_output_tokens','thinking_budget','thinking','reasoning_effort','chat_template_kwargs'):
        data.pop(field,None)
    if settings['output_tokens']:data['max_tokens']=settings['output_tokens']
    mode=settings['mode']
    data.update(thinking={'type':'disabled' if mode=='off' else 'enabled'},stream=False)
    if mode!='off':data['reasoning_effort']=mode
    if config['provider']=='cmecloud':data['temperature']=0.1
    elif mode!='off':data.pop('temperature',None)
    return data

def load_settings(provider=None):
    data = {}
    if SETTINGS.exists():
        data = json.loads(SETTINGS.read_text(encoding='utf-8'))
    selected = provider or data.get('provider', 'deepseek')
    if selected == 'local':
        selected = 'deepseek'
    if selected not in PROVIDERS:
        raise ValueError('未知的分析模型选项。')
    base_url, model = PROVIDERS[selected]
    profiles = {key: value for key, value in data.get('profiles', {}).items() if key in PROVIDERS}
    # Migrate the original single-provider file without decrypting or copying a key
    # to a different provider. Older local selection retained the DeepSeek fields.
    legacy_provider = data.get('provider', 'local')
    if not profiles and data.get('protected_key'):
        legacy_provider = 'deepseek' if legacy_provider == 'local' else legacy_provider
    if not profiles and legacy_provider in PROVIDERS:
        profiles[legacy_provider] = {k: data[k] for k in ('base_url', 'model', 'protected_key',*MODE_FIELDS) if k in data}
    defaults = {'provider': selected, 'base_url': base_url, 'model': model}
    defaults.update(profiles.get(selected, {}))
    defaults.update(mode_options(defaults))
    defaults['profiles'] = profiles
    return defaults

def validate(config):
    if config['provider'] not in PROVIDERS:
        raise ValueError('请选择客户端支持的分析模型。')
    location = urlsplit(config['base_url'])
    if location.scheme != 'https' or not location.netloc or location.username or location.password or location.query or location.fragment:
        raise ValueError('API 地址必须是无账号、查询参数的 HTTPS 接口根地址。')
    if not config['model'].strip():
        raise ValueError('请填写服务商提供的模型 ID。')
    settings=mode_options(config)
    if settings['mode'] not in MODES[config['provider']]:raise ValueError('当前模型不支持所选模式。')
    if type(settings['output_tokens']) is not int or settings['output_tokens']<0:raise ValueError('输出上限须为非负整数，0 表示不指定。')
    if type(settings['timeout_seconds']) is not int or not 1<=settings['timeout_seconds']<=86400:raise ValueError('等待时间须为 1–86400 秒。')

def api_key(config):
    encrypted = config.get('protected_key')
    variable = 'CMECLOUD_API_KEY' if config['provider']=='cmecloud' else 'DEEPSEEK_API_KEY'
    return protect(encrypted, True) if encrypted else os.environ.get(variable, '').strip()

def save_settings(provider, base_url, model, key='',*,mode=None,output_tokens=None,timeout_seconds=None):
    config = load_settings(provider)
    address = base_url.strip().rstrip('/')
    if provider == 'cmecloud' and address.endswith('/messages'):
        address = address[:-len('/messages')]
    if address.endswith('/chat/completions'):address=address[:-len('/chat/completions')]
    if urlsplit(address).netloc != urlsplit(config['base_url']).netloc:
        config.pop('protected_key', None)
    config.update(provider=provider, base_url=address, model=model.strip())
    for field,value in [('mode',mode),('output_tokens',output_tokens),('timeout_seconds',timeout_seconds)]:
        if value is not None:config[field]=value
    validate(config)
    if key.strip():
        config['protected_key'] = protect(key.strip())
    if not api_key(config):
        raise ValueError('请填写 API Key；密钥将由 Windows 加密保存在本机。')
    config['profiles'][provider] = {k: config[k] for k in ('base_url', 'model', 'protected_key',*MODE_FIELDS) if k in config}
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    temporary = SETTINGS.with_suffix('.part')
    temporary.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding='utf-8')
    temporary.replace(SETTINGS)

def ensure_backend():
    config = load_settings()
    validate(config)
    if not api_key(config):
        raise ValueError('当前 API 尚未配置密钥，请打开「分析模型设置」。')

def request_api(payload, config):
    validate(config)
    key = api_key(config)
    if not key:
        raise ValueError('当前 API 尚未配置密钥，请打开「分析模型设置」。')
    label = {'cmecloud':'移动云 GLM API','deepseek':'DeepSeek API'}[config['provider']]
    data = dict(payload)
    data['messages'] = [dict(message) for message in payload['messages']]
    schema = data['response_format']['json_schema']['schema']
    data['messages'][0]['content'] += '\n只输出一个符合以下结构的 JSON 对象，不要 Markdown：\n' + json.dumps(schema, ensure_ascii=False)
    data['response_format'] = {'type': 'json_object'}
    data['model'] = config['model']
    data.pop('chat_template_kwargs', None)
    endpoint = '/chat/completions'
    data=apply_mode(data,config)
    request = Request(config['base_url'].rstrip('/') + endpoint,
                      json.dumps(data, ensure_ascii=False).encode('utf-8'),
                      {'Content-Type': 'application/json', 'Authorization': 'Bearer ' + key})
    try:
        with build_opener(NoRedirect()).open(request, timeout=mode_options(config)['timeout_seconds']) as response:
            result = json.load(response)
    except HTTPError as error:
        messages = {401: '密钥无效或没有调用权限', 402: '余额不足', 403: '无权访问此模型',
                    404: '接口地址或模型 ID 不正确', 429: '请求过于频繁或额度受限'}
        raise RuntimeError(f'{label} 请求失败（HTTP {error.code}）：' + messages.get(error.code, '服务暂时不可用或请求参数不受支持')) from None
    except (URLError, TimeoutError):
        raise RuntimeError(label + '连接失败或超时，请检查网络和接口地址。') from None
    except (ValueError, UnicodeError):
        raise RuntimeError(label + '没有返回有效 JSON。') from None
    # Keep diagnostics without credentials, dialogue or private model reasoning.
    from audit import write_json
    first = (result.get('choices') or [{}])[0]
    reason = first.get('finish_reason')
    text_size = len((first.get('message') or {}).get('content') or '')
    write_json(LOGS/'last-model-response.json', {'provider': config['provider'],
               'model':result.get('model'), 'finish_reason':reason, 'content_length':text_size,
               'usage':result.get('usage', {}), 'max_tokens':data.get('max_tokens'),
               'reasoning_effort':data.get('reasoning_effort'),'model_mode':mode_options(config)})
    return result

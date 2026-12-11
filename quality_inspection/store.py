"""Private database, credentials and file roots owned only by quality inspection."""
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from cryptography.fernet import Fernet


class Store:
    def __init__(self, root=None):
        self.root=Path(root or os.environ.get('QI_DATA_ROOT') or Path.home()/'.chen-quality-inspection').resolve()
        for name in ('keys','recordings','exports','logs','tmp'):
            (self.root/name).mkdir(parents=True,exist_ok=True)
        self.db_path=self.root/'quality.sqlite3'
        key=self.root/'keys'/'data.key'
        if not key.exists():
            try:
                with key.open('xb') as f:f.write(Fernet.generate_key())
                key.chmod(0o600)
            except FileExistsError:pass
        self.cipher=Fernet(key.read_bytes())
        with self.db() as db:
            for statement in SCHEMA.split(';'):
                if statement.strip():db.execute(statement)
        setup=self.root/'keys'/'setup-code'
        if not self.meta('owner') and not setup.exists():
            try:
                with setup.open('x',encoding='utf-8') as f:
                    configured=os.environ.get('QI_SETUP_HASH','')
                    if configured and (len(configured)!=64 or any(c not in '0123456789abcdef' for c in configured)):raise ValueError('初始化校验值无效。')
                    f.write('sha256:'+configured if configured else secrets.token_urlsafe(32))
                setup.chmod(0o600)
            except FileExistsError:pass

    @contextmanager
    def db(self):
        conn=sqlite3.connect(self.db_path,timeout=15)
        conn.row_factory=sqlite3.Row
        conn.execute('PRAGMA foreign_keys=ON')
        conn.execute('PRAGMA busy_timeout=15000')
        try:
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback();raise
        finally:conn.close()

    def meta(self,key,default=None):
        with self.db() as db:row=db.execute('SELECT value FROM meta WHERE key=?',(key,)).fetchone()
        return json.loads(row['value']) if row else default

    def set_meta(self,key,value):
        with self.db() as db:db.execute('INSERT OR REPLACE INTO meta VALUES(?,?)',(key,json.dumps(value,ensure_ascii=False)))

    def encrypt(self,value):return self.cipher.encrypt(json.dumps(value,ensure_ascii=False).encode()).decode()
    def decrypt(self,value):return json.loads(self.cipher.decrypt(value.encode()))

    def setup(self,code,username,password):
        if not username.strip() or len(password)<12:raise ValueError('账号不能为空，密码至少12位。')
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            if db.execute("SELECT 1 FROM meta WHERE key='owner'").fetchone():raise ValueError('质检账号已经初始化。')
            path=self.root/'keys'/'setup-code'
            expected=path.read_text(encoding='utf-8') if path.exists() else ''
            actual=digest(code) if expected.startswith('sha256:') else code
            expected=expected.removeprefix('sha256:')
            if not expected or not hmac.compare_digest(actual.encode(),expected.encode()):raise ValueError('初始化码无效。')
            salt=secrets.token_hex(16)
            owner={'username':username.strip(),'salt':salt,'hash':hashlib.pbkdf2_hmac('sha256',password.encode(),salt.encode(),600000).hex()}
            db.execute('INSERT INTO meta VALUES(?,?)',('owner',json.dumps(owner)))
        path.unlink(missing_ok=True)

    def login(self,username,password,identity):
        now=time.time()
        with self.db() as db:
            db.execute('DELETE FROM failures WHERE at<?',(now-900,))
            if db.execute('SELECT count(*) FROM failures WHERE identity=?',(identity,)).fetchone()[0]>=6:return None
        owner=self.meta('owner')
        valid=bool(owner and hmac.compare_digest(username.encode(),owner['username'].encode()) and hmac.compare_digest(
            hashlib.pbkdf2_hmac('sha256',password.encode(),owner['salt'].encode(),600000).hex(),owner['hash']))
        with self.db() as db:
            if not valid:
                db.execute('INSERT INTO failures VALUES(?,?)',(identity,now));return None
            token=secrets.token_urlsafe(32);csrf=secrets.token_urlsafe(24)
            db.execute('DELETE FROM sessions WHERE expires<?',(now,))
            db.execute('INSERT INTO sessions VALUES(?,?,?)',(digest(token),csrf,now+86400*14))
        return token

    def session(self,token):
        if not token:return None
        with self.db() as db:row=db.execute('SELECT csrf FROM sessions WHERE token=? AND expires>?',(digest(token),time.time())).fetchone()
        return dict(row) if row else None

    def settings(self,private=False):
        saved=self.meta('settings',{})
        if saved.get('secret'):
            secret=self.decrypt(saved.pop('secret'))
            if private:saved.update(secret)
            else:
                saved['has_api_key']=bool(secret.get('api_key'));saved['has_platform_password']=bool(secret.get('platform_password'))
        return saved

    def save_settings(self,data):
        old=self.settings(True)
        provider=data.get('provider','deepseek')
        if provider not in ('deepseek','cmecloud'):raise ValueError('请选择 DeepSeek 或 GLM。')
        mode=data.get('mode','off' if provider=='deepseek' else 'max')
        if mode not in (('off','low','high','max') if provider=='deepseek' else ('low','high','max')):raise ValueError('模型模式无效。')
        data={key:data.get(key,'') for key in ('provider','model','mode','platform_username','output_tokens','timeout_seconds')}
        if not data['model'].strip():raise ValueError('请填写模型 ID。')
        data['output_tokens']=int(data['output_tokens'] or 0);data['timeout_seconds']=int(data['timeout_seconds'] or 600)
        if not 0<=data['output_tokens']<=1000000 or not 1<=data['timeout_seconds']<=86400:raise ValueError('模型额度或等待时间无效。')
        api_key=old.get('api_key','') if provider==old.get('provider') else ''
        password=old.get('platform_password','') if data['platform_username']==old.get('platform_username') else ''
        # Secrets are supplied separately; never include them in public task snapshots.
        return data,api_key,password

    def create_device(self,name):
        if not name.strip() or len(name)>80:raise ValueError('请填写执行电脑名称。')
        identity=uuid.uuid4().hex;token=secrets.token_urlsafe(40)
        with self.db() as db:db.execute('INSERT INTO devices(id,name,token,seen) VALUES(?,?,?,0)',(identity,name.strip(),digest(token)))
        return identity,token

    def device(self,token):
        with self.db() as db:row=db.execute('SELECT * FROM devices WHERE token=? AND enabled=1',(digest(token),)).fetchone()
        return dict(row) if row else None

    def enqueue(self,device_id,kind,payload):
        if kind not in ('inspect','filters','reanalyze','delete'):raise ValueError('不支持的任务类型。')
        identity=uuid.uuid4().hex
        with self.db() as db:
            if not db.execute('SELECT 1 FROM devices WHERE id=? AND enabled=1',(device_id,)).fetchone():raise ValueError('请选择有效的执行电脑。')
            db.execute('INSERT INTO jobs(id,device_id,kind,status,payload,created) VALUES(?,?,?,?,?,?)',
                       (identity,device_id,kind,'queued',json.dumps(payload,ensure_ascii=False),time.time()))
        return identity

    def claim(self,device_id):
        now=time.time()
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('UPDATE devices SET seen=? WHERE id=?',(now,device_id))
            db.execute("UPDATE jobs SET status=CASE WHEN cancel=1 THEN 'cancelled' ELSE 'queued' END,message='连接恢复后继续执行或上传已保存材料。' WHERE device_id=? AND status='running' AND lease_until<?",(device_id,now))
            if db.execute("SELECT 1 FROM jobs WHERE device_id=? AND status='running'",(device_id,)).fetchone():return None
            job=db.execute("SELECT * FROM jobs WHERE device_id=? AND status='queued' ORDER BY created LIMIT 1",(device_id,)).fetchone()
            if not job:return None
            lease=secrets.token_urlsafe(24)
            db.execute("UPDATE jobs SET status='running',lease=?,lease_until=? WHERE id=?",(lease,now+90,job['id']))
        return {'id':job['id'],'kind':job['kind'],'payload':json.loads(job['payload']),'lease':lease,'settings':self.settings(True)}

    def leased(self,db,job_id,device_id,lease):
        row=db.execute('SELECT * FROM jobs WHERE id=? AND device_id=?',(job_id,device_id)).fetchone()
        if not row or row['status']!='running' or row['lease_until']<time.time() or not hmac.compare_digest(row['lease'] or '',lease or ''):
            raise ValueError('任务租约已失效。')
        return row

    def record_dir(self,identity):
        if not isinstance(identity,str) or len(identity)!=32 or any(c not in '0123456789abcdef' for c in identity):raise ValueError('材料标识无效。')
        result=self.root/'recordings'/identity
        if result.is_symlink() or result.resolve().parent != (self.root/'recordings').resolve():raise ValueError('材料目录无效。')
        return result


def digest(value):return hashlib.sha256(value.encode()).hexdigest()


SCHEMA='''
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY,csrf TEXT NOT NULL,expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS failures(identity TEXT NOT NULL,at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS devices(id TEXT PRIMARY KEY,name TEXT NOT NULL,token TEXT NOT NULL UNIQUE,seen REAL NOT NULL DEFAULT 0,enabled INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,device_id TEXT NOT NULL REFERENCES devices(id),kind TEXT NOT NULL,status TEXT NOT NULL,payload TEXT NOT NULL,created REAL NOT NULL,lease TEXT,lease_until REAL DEFAULT 0,cancel INTEGER DEFAULT 0,message TEXT DEFAULT '',result TEXT DEFAULT '{}');
CREATE TABLE IF NOT EXISTS records(id TEXT PRIMARY KEY,job_id TEXT NOT NULL REFERENCES jobs(id),source_key TEXT NOT NULL,metadata TEXT NOT NULL,report TEXT NOT NULL,transcript TEXT NOT NULL,audio_sha TEXT,audio_size INTEGER DEFAULT 0,audio_ready INTEGER DEFAULT 0,review TEXT DEFAULT '{}',UNIQUE(job_id,source_key));
CREATE TABLE IF NOT EXISTS rules(id TEXT PRIMARY KEY,name TEXT NOT NULL,text TEXT NOT NULL,version INTEGER NOT NULL DEFAULT 1,enabled INTEGER NOT NULL DEFAULT 1,updated REAL NOT NULL);
CREATE TABLE IF NOT EXISTS schedules(id TEXT PRIMARY KEY,device_id TEXT NOT NULL REFERENCES devices(id),name TEXT NOT NULL,hour INTEGER NOT NULL,minute INTEGER NOT NULL,payload TEXT NOT NULL,enabled INTEGER DEFAULT 1,last_day TEXT DEFAULT '');
'''

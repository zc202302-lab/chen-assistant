import hashlib
import io
import json
import tempfile
import time
import unittest
import wave
from datetime import datetime, timezone, timedelta
from pathlib import Path

from fastapi.testclient import TestClient
from starlette.datastructures import FormData

from quality_inspection.web import create_app, make_payload, dispatch_schedules, dialogue_turns

P='/quality-inspection'


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.app=create_app(self.temp.name)
        self.store=self.app.state.store
        self.client=TestClient(self.app,base_url='https://testserver')
        code=(self.store.root/'keys/setup-code').read_text()
        self.store.setup(code,'质检管理员','test-password-12345')
        token=self.store.login('质检管理员','test-password-12345','test')
        self.client.cookies.set('qi_session',token)
        self.csrf=self.store.session(token)['csrf']
        self.device,self.token=self.store.create_device('独立执行电脑')
        self.headers={'Authorization':'Bearer '+self.token}

    def tearDown(self):
        self.client.close();self.temp.cleanup()

    def post(self,path,**data):
        return self.client.post(P+path,data={'csrf':self.csrf,**data},follow_redirects=False)

    def job(self):
        identity=self.store.enqueue(self.device,'inspect',{'filters':{}})
        job=self.store.claim(self.device)
        self.assertEqual(job['id'],identity)
        return job

    def record(self,job,qa='QA-1',audio=b''):
        response=self.client.post(P+'/agent/jobs/'+job['id']+'/records',headers=self.headers,json={
            'lease':job['lease'],'source_key':qa,'metadata':{'record':qa,'number':3,'start':'10:00:00','hits':['10:01:00']},
            'report':{'decision':'倾向非推诿','summary':'客户咨询业务','rule_reason':'员工已协助办理'},
            'transcript':{'segments':[{'speaker':'营业员','platform_time':'10:01:00','text':'不能办是指另一个渠道'}]},
            'audio_size':len(audio),'audio_sha':hashlib.sha256(audio).hexdigest() if audio else None})
        self.assertEqual(response.status_code,200,response.text)
        return response.json()['id']

    def complete(self,job):
        response=self.client.post(P+'/agent/jobs/'+job['id']+'/complete',headers=self.headers,
            json={'lease':job['lease'],'status':'done','result':{}})
        self.assertEqual(response.status_code,200,response.text)

    def test_authentication_is_independent_and_csrf_required(self):
        anonymous=TestClient(self.app,base_url='https://testserver')
        anonymous.cookies.set('session','main-app-session')
        response=anonymous.get(P+'/results',follow_redirects=False)
        self.assertEqual(response.status_code,303)
        self.assertEqual(anonymous.get(P+'/agent/claim').status_code,401)
        self.assertEqual(self.client.post(P+'/devices',data={'name':'bad'}).status_code,403)
        self.assertIsNone(self.store.login('质检管理员','wrong','wrong'))
        with self.assertRaises(ValueError):self.store.setup('fake','other','test-password-12345')
        anonymous.close()

    def test_public_pages_and_all_private_templates(self):
        for path in ('','/devices','/rules','/results','/settings','/login','/health'):
            response=self.client.get(P+path)
            self.assertEqual(response.status_code,200,(path,response.text))
        self.assertEqual(self.client.get(P+'/assets/app.css').status_code,200)
        package=self.client.get(P+'/devices/installer')
        self.assertEqual(package.status_code,200)
        import zipfile
        with zipfile.ZipFile(io.BytesIO(package.content)) as archive:
            self.assertIn('quality_inspection/agent.py',archive.namelist())
            self.assertFalse(any('bootstrap' in name for name in archive.namelist()))

    def test_reanalysis_uses_original_computer_and_new_rule_snapshot(self):
        job=self.job();identity=self.record(job);self.complete(job)
        self.post('/rules',name='新规则',text='以正常协助为准',enabled='1')
        response=self.post('/results/'+identity+'/reanalyze')
        self.assertEqual(response.status_code,303)
        claimed=self.store.claim(self.device)
        self.assertEqual(claimed['kind'],'reanalyze')
        self.assertEqual(claimed['payload']['source_job'],job['id'])
        self.assertEqual(len(claimed['payload']['rules']),1)

    def test_disabling_computer_revokes_running_lease(self):
        job=self.job()
        self.assertEqual(self.post('/devices/'+self.device+'/disable').status_code,303)
        self.assertEqual(self.client.get(P+'/agent/claim',headers=self.headers).status_code,401)
        with self.store.db() as db:self.assertEqual(db.execute('SELECT status FROM jobs WHERE id=?',(job['id'],)).fetchone()[0],'cancelled')

    def test_secret_storage_and_rendering(self):
        response=self.post('/settings',provider='deepseek',model='deepseek-flash',mode='high',api_key='VERY-SECRET-KEY',
            platform_username='test',platform_password='VERY-SECRET-PASS',output_tokens='0',timeout_seconds='600')
        self.assertEqual(response.status_code,303,response.text)
        self.assertNotIn('VERY-SECRET',self.store.meta('settings')['secret'])
        html=self.client.get(P+'/settings').text
        self.assertNotIn('VERY-SECRET',html)
        self.assertEqual(self.store.settings(True)['api_key'],'VERY-SECRET-KEY')
        self.assertNotIn('api_key',self.store.settings())

    def test_lease_exclusivity_and_reconnect(self):
        job=self.job()
        self.assertIsNone(self.store.claim(self.device))
        with self.store.db() as db:db.execute('UPDATE jobs SET lease_until=? WHERE id=?',(time.time()-1,job['id']))
        resumed=self.store.claim(self.device)
        self.assertEqual(resumed['id'],job['id'])
        self.assertNotEqual(resumed['lease'],job['lease'])
        response=self.client.post(P+'/agent/jobs/'+job['id']+'/complete',headers=self.headers,
            json={'lease':job['lease'],'status':'done'})
        self.assertEqual(response.status_code,400)
        self.assertEqual(response.headers['content-type'],'application/json')

    def test_audio_integrity_range_idempotence_and_export(self):
        buf=io.BytesIO()
        with wave.open(buf,'wb') as audio:
            audio.setnchannels(1);audio.setsampwidth(2);audio.setframerate(8000);audio.writeframes(b'\0'*16000)
        content=buf.getvalue();job=self.job();identity=self.record(job,audio=content)
        self.assertEqual(self.record(job,audio=content),identity)
        headers={**self.headers,'X-Job-Id':job['id'],'X-Job-Lease':job['lease'],'X-Record-Id':identity}
        bad=self.client.put(P+'/agent/audio',headers=headers,content=b'wrong')
        self.assertEqual(bad.status_code,400)
        self.assertFalse((self.store.record_dir(identity)/'original.wav').exists())
        good=self.client.put(P+'/agent/audio',headers=headers,content=content)
        self.assertEqual(good.status_code,200,good.text)
        response=self.client.get(P+'/results/'+identity+'/audio',headers={'Range':'bytes=0-43'})
        self.assertEqual(response.status_code,206)
        self.assertEqual(response.content,content[:44])
        detail=self.client.get(P+'/results/'+identity)
        self.assertEqual(detail.status_code,200,detail.text)
        self.assertIn('不能办是指另一个渠道',detail.text)
        exported=self.client.get(P+'/results/'+identity+'/export')
        self.assertEqual(exported.status_code,200)
        self.assertFalse(list((self.store.root/'exports').iterdir()))

    def test_cross_device_and_path_boundaries(self):
        job=self.job();identity=self.record(job)
        _,token=self.store.create_device('another')
        response=self.client.post(P+'/agent/jobs/'+job['id']+'/heartbeat',headers={'Authorization':'Bearer '+token},json={'lease':job['lease']})
        self.assertEqual(response.status_code,400)
        for path in ('../outside','a'*31,'/'+'a'*32):
            with self.assertRaises(ValueError):self.store.record_dir(path)
        self.assertEqual(self.client.get(P+'/results/'+identity).status_code,200)

    def test_retry_can_complete_a_previously_missing_audio_manifest(self):
        job=self.job();identity=self.record(job,'QA-recovery')
        content=b'newly-recovered-audio'
        self.assertEqual(self.record(job,'QA-recovery',content),identity)
        headers={**self.headers,'X-Job-Id':job['id'],'X-Job-Lease':job['lease'],'X-Record-Id':identity}
        response=self.client.put(P+'/agent/audio',headers=headers,content=content)
        self.assertEqual(response.status_code,200,response.text)
        with self.store.db() as db:self.assertEqual(db.execute('SELECT audio_ready FROM records WHERE id=?',(identity,)).fetchone()[0],1)

    def test_bulk_delete_removes_all_matching_qa_materials_only(self):
        first=self.job();a=self.record(first,'QA-shared');self.complete(first)
        second=self.job();b=self.record(second,'QA-shared');c=self.record(second,'QA-keep')
        for identity in (a,b,c):
            folder=self.store.record_dir(identity);folder.mkdir();(folder/'original.wav').write_bytes(b'audio')
        self.assertEqual(self.post('/results/delete',ids=a,confirm='DELETE').status_code,400)
        self.complete(second)
        response=self.post('/results/delete',ids=a,confirm='DELETE')
        self.assertEqual(response.status_code,303,response.text)
        self.assertFalse(self.store.record_dir(a).exists());self.assertFalse(self.store.record_dir(b).exists())
        self.assertTrue(self.store.record_dir(c).exists())
        self.assertEqual(self.client.get(P+'/results/'+a).status_code,404)

    def test_filters_preserve_platform_contract_and_rule_snapshots(self):
        fields={'deptCodes':{'multiple':True,'options':[{'value':100,'label':'测试门店'}]},
            'deptTypeIds':{'multiple':True,'options':[{'value':'type','label':'分类'}]},
            'checkRuleIds':{'multiple':True,'options':[{'value':1,'label':'引导到10086'},{'value':2,'label':'业务办理推诿'}]}}
        self.store.set_meta('filter_schema',{'fields':fields})
        self.assertEqual(self.post('/rules',name='测试规则',text='正常协助办理不属于推诿',enabled='1').status_code,303)
        data=FormData([('start_date','2026-12-01'),('end_date','2026-12-02'),('before','20'),('after','3'),
            ('deptCodes','100'),('deptTypeIds','"type"'),('checkRuleIds','1'),('checkRuleIds','2')])
        payload=make_payload(data,self.store)
        self.assertEqual(payload['filters']['recordDate'],['2026-12-01','2026-12-02'])
        self.assertEqual(payload['filters']['deptCodes'],[{'deptCode':100,'deptName':'测试门店'}])
        self.assertEqual(payload['filters']['deptTypeIdsList'],{'values':['type'],'logic':'any'})
        self.assertEqual(payload['filters']['checkRuleIds'],[1,2])
        self.assertEqual(payload['focus_rules'],['引导到10086','业务办理推诿'])
        self.assertEqual(len(payload['rules']),1)
        with self.assertRaises(ValueError):make_payload(FormData([*data.multi_items(),('jobId','untrusted')]),self.store)

    def test_schedule_runs_once_per_beijing_day(self):
        payload={'filters':{},'before':10,'after':10}
        with self.store.db() as db:db.execute('INSERT INTO schedules(id,device_id,name,hour,minute,payload) VALUES(?,?,?,?,?,?)',
            ('schedule',self.device,'daily',8,0,json.dumps(payload)))
        now=datetime(2026,12,11,9,tzinfo=timezone(timedelta(hours=8)))
        dispatch_schedules(self.store,now);dispatch_schedules(self.store,now)
        with self.store.db() as db:jobs=db.execute('SELECT * FROM jobs').fetchall()
        self.assertEqual(len(jobs),1)
        self.assertEqual(json.loads(jobs[0]['payload'])['filters']['recordDate'],['2026-12-10','2026-12-10'])

    def test_transcript_merging_preserves_original_timestamps(self):
        rows=[{'speaker':'营业员（甲）','platform_time':'08:00:01','text':'稍等'},
            {'speaker':'营业员（甲）','platform_time':'08:00:03','text':'帮您查'},
            {'speaker':'客户','platform_time':'08:00:05','text':'谢谢'}]
        turns=dialogue_turns(rows)
        self.assertEqual(len(turns),2);self.assertEqual(turns[0]['items'],rows[:2])


if __name__=='__main__':unittest.main()

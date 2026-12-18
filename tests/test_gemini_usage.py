import datetime as dt
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch
import requests
from fastapi.testclient import TestClient
from studio.api import app
from studio.gemini_keys import KeyPool, GeminiClients
from studio.gemini_usage import (register,record,dashboard,queue_check,claim_check,finish_check,check_credentials,periods,tokens,db)

class UsageTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        p=patch.dict(os.environ,{'STUDIO_DATA':self.tmp.name});p.start();self.addCleanup(p.stop)
        self.entries=[('GEMINI_API_KEY_01','test-secret-A'),('GEMINI_API_KEY_02','test-secret-B')]
        register(self.entries,restart=True)
    def test_sdk_and_rest_usage(self):
        sdk=NS(usage_metadata=NS(prompt_token_count=20,candidates_token_count=8,thoughts_token_count=2,total_token_count=30))
        rest=NS(status_code=200,json=lambda:{'usageMetadata':{'promptTokenCount':40,'candidatesTokenCount':9,'thoughtsTokenCount':1,'totalTokenCount':50}})
        self.assertEqual(tokens(sdk),(20,8,2,30));self.assertEqual(tokens(rest),(40,9,1,50))
        for x in [sdk,rest]:record(*self.entries[0],'model-a','generation','success',x)
        k=dashboard()['keys'][0];self.assertEqual(k['today']['total'],80);self.assertEqual(k['today']['successful'],2);self.assertEqual(k['models'][0]['model'],'model-a')
    def test_interactions_usage_and_unknown(self):
        self.assertEqual(tokens(NS(usage=NS(total_input_tokens=1,total_output_tokens=2,total_tokens=3))),(1,2,None,3))
        record(*self.entries[0],'image','generation','success',NS());k=dashboard()['keys'][0];self.assertEqual(k['today']['missing_tokens'],1);self.assertEqual(k['today']['total'],0)
    def test_metadata_not_generation(self):
        record(*self.entries[0],'model-a','metadata','success',NS());self.assertEqual(dashboard()['keys'][0]['today']['attempts'],0)
    def test_switch_accounting(self):
        # Existing behavior verified using artificial credentials and responses only.
        env=dict(self.entries);env['GEMINI_INVALID_KEY_FAILOVER']='on';pool=KeyPool(env)
        def op(k):
            if k==self.entries[0][1]:return NS(status_code=401)
            return NS(usage_metadata=NS(total_token_count=9))
        pool.call(op,model='text');a,b=dashboard()['keys'];self.assertEqual(a['today']['attempts'],1);self.assertEqual(b['today']['total'],9)
    def test_429_recorded_without_switch(self):
        pool=KeyPool(dict(self.entries));pool.call(lambda k:NS(status_code=429),model='text');a,b=dashboard()['keys'];self.assertEqual(a['today']['rate_errors'],1);self.assertEqual(b['today']['attempts'],0);self.assertEqual(a['last_quota']['model'],'text')
    def test_check_queue_and_status(self):
        self.assertEqual(queue_check(),'queued');self.assertEqual(queue_check(),'queued');self.assertTrue(claim_check());self.assertFalse(claim_check())
        def request(url,headers,**kw):
            self.assertTrue(url.endswith('/models'));self.assertFalse(kw['allow_redirects']);return NS(status_code=200 if headers['x-goog-api-key']=='test-secret-A' else 401)
        check_credentials(self.entries,request);finish_check();d=dashboard();self.assertEqual([k['check_status'] for k in d['keys']],['metadata access OK','invalid credential']);self.assertEqual(d['monitor']['state'],'finished');self.assertEqual(queue_check(),'cooldown')
    def test_network_and_permission(self):
        def request(url,headers,**kw):
            if headers['x-goog-api-key']=='test-secret-A':raise requests.Timeout('test-secret-A')
            return NS(status_code=403)
        check_credentials(self.entries,request);self.assertEqual([k['check_status'] for k in dashboard()['keys']],['network error','HTTP 403'])
    def test_replaced_key_does_not_inherit(self):
        record(*self.entries[0],'text','generation','success',NS(usage_metadata=NS(total_token_count=19)));register([(self.entries[0][0],'replacement-secret')]);d=dashboard();self.assertEqual(d['keys'][0]['today']['total'],0);self.assertEqual(d['history'][-1]['total'],19)
    def test_no_credentials_leaked(self):
        c=TestClient(app);r=c.get('/api/gemini/usage');self.assertEqual(r.status_code,200);self.assertNotIn('test-secret',r.text);self.assertNotIn('test-secret',Path(self.tmp.name,'gemini_usage.sqlite3').read_bytes().decode('latin1'));self.assertIsNone(r.json()['remaining_quota']);self.assertEqual(c.post('/api/gemini/check',headers={'origin':'https://evil.example'}).status_code,403);self.assertEqual(c.post('/api/gemini/check').json()['state'],'queued')
    def test_dst_reset(self):
        day,month,reset=periods(dt.datetime(2026,12,8,5,tzinfo=dt.timezone.utc));self.assertEqual(reset.astimezone(dt.timezone.utc).hour,8)
        day,month,reset=periods(dt.datetime(2026,7,8,5,tzinfo=dt.timezone.utc));self.assertEqual(reset.astimezone(dt.timezone.utc).hour,7)
    def test_history_excludes_yesterday_from_today(self):
        record(*self.entries[0],'text','generation','success',NS(usage_metadata=NS(total_token_count=10)))
        day,_,_=periods()
        with db() as c:c.execute('UPDATE events SET at=?',(day.timestamp()-1,))
        d=dashboard();self.assertEqual(d['keys'][0]['today']['total'],0);self.assertEqual(d['history'][-2]['total'],10)
    def test_api_ui(self):
        c=TestClient(app);self.assertIn('id="gemini-check"',c.get('/').text);self.assertEqual(c.get('/static/gemini-dashboard.js').status_code,200)
    def test_offline_and_restart(self):
        with db() as c:c.execute('UPDATE monitor SET heartbeat=0')
        self.assertEqual(queue_check(),'worker offline');register(self.entries);queue_check();claim_check();register(self.entries,restart=True);self.assertEqual(dashboard()['monitor']['state'],'interrupted')

if __name__=='__main__':unittest.main()

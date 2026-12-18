import io
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from studio.gemini_keys import KeyPool, GeminiClients, configured_keys, all_secret_keys, redact

class ApiError(Exception):
    def __init__(self, code, text=''):
        self.code=code
        super().__init__(text)

class LoggingTests(unittest.TestCase):
    def setUp(self):
        self.env={'GEMINI_API_KEY_03':'fake-secret-three','GEMINI_API_KEY_01':'fake-secret-one', 'GEMINI_API_KEY_02':'fake-secret-two','GEMINI_API_KEYS':'obsolete-secret'}
        self.output=io.StringIO()
        self.capture=redirect_stdout(self.output)
        self.capture.__enter__()
        self.addCleanup(self.capture.__exit__, None, None, None)

    def test_numbered_precedence_dedup_and_gaps(self):
        self.env['GEMINI_API_KEY_02']=self.env['GEMINI_API_KEY_01']
        self.env['GEMINI_API_KEY_10']='last-secret'
        self.assertEqual(configured_keys(self.env), ('fake-secret-one','fake-secret-three','last-secret'))
        self.assertIn('obsolete-secret',all_secret_keys(self.env))
        self.assertEqual(KeyPool(self.env).labels,('GEMINI_API_KEY_01','GEMINI_API_KEY_03','GEMINI_API_KEY_10'))

    def test_invalid_sdk_fallback_and_sticky_success(self):
        self.env['GEMINI_INVALID_KEY_FAILOVER']='on'
        p=KeyPool(self.env)
        c=GeminiClients(p,lambda k: SimpleNamespace(key=k))
        seen=[]
        def op(client):
            seen.append(client.key)
            if client.key==p.keys[0]: raise ApiError(401,'fake-secret-one')
            return 'ok'
        self.assertEqual(c.call(op),'ok')
        self.assertEqual(c.call(op),'ok')
        self.assertEqual(seen,[p.keys[0],p.keys[1],p.keys[1]])
        log=self.output.getvalue()
        self.assertIn('GEMINI_API_KEY_01: HTTP 401',log)
        self.assertIn('Switching GEMINI_API_KEY_01 -> GEMINI_API_KEY_02',log)
        self.assertIn('GEMINI_API_KEY_02: API request successful',log)
        self.assertNotIn('fake-secret',log)

    def test_rest_invalid_400_vs_other_400(self):
        self.env['GEMINI_INVALID_KEY_FAILOVER']='on'
        p=KeyPool(self.env)
        bad=SimpleNamespace(status_code=400,json=lambda:{'error':{'details':[{'reason':'API_KEY_INVALID'}]}})
        ok=SimpleNamespace(status_code=200)
        self.assertIs(p.call(lambda k:bad if k==p.keys[0] else ok),ok)
        self.assertEqual(p.index,1)
        generic=SimpleNamespace(status_code=400,json=lambda:{'error':{'message':'Invalid schema'}})
        self.assertIs(p.call(lambda k:generic),generic)
        self.assertEqual(p.index,1)

    def test_auth_disabled_and_quota_disabled(self):
        p=KeyPool(self.env)
        for status in (401,403,429):
            self.assertEqual(p.call(lambda k:SimpleNamespace(status_code=status)).status_code,status)
            self.assertEqual(p.index,0)
        self.assertIn('quota',self.output.getvalue().lower())
        self.assertIn('HTTP 403',self.output.getvalue())

    def test_quota_authorized_and_exhaustion(self):
        self.env['GEMINI_QUOTA_FAILOVER']='authorized'
        p=KeyPool(self.env)
        seen=[]
        def op(k):
            seen.append(k)
            return SimpleNamespace(status_code=429)
        self.assertEqual(p.call(op).status_code,429)
        self.assertEqual(seen,list(p.keys))
        self.assertIn('No remaining configured credential',self.output.getvalue())

    def test_network_error_never_switches(self):
        self.env.update(GEMINI_QUOTA_FAILOVER='authorized',GEMINI_INVALID_KEY_FAILOVER='on')
        p=KeyPool(self.env)
        def op(k): raise TimeoutError('test')
        with self.assertRaises(TimeoutError): p.call(op)
        self.assertEqual(p.index,0)

    def test_redact_legacy_unused_and_authorization_key_formats(self):
        self.assertEqual(redact('obsolete-secret AQ.example-key AIzaexample',all_secret_keys(self.env)),'[redacted] [redacted] [redacted]')

if __name__=='__main__': unittest.main()

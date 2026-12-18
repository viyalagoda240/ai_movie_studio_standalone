import unittest
from types import SimpleNamespace
from studio.gemini_keys import configured_keys, redact, KeyPool, GeminiClients


class ApiError(Exception):
    def __init__(self, code):
        self.code = code


class KeysTests(unittest.TestCase):
    def pool(self, enabled=True):
        return KeyPool({'GEMINI_API_KEYS':'key-a,key-b,key-c,key-a', 'GEMINI_QUOTA_FAILOVER':'authorized' if enabled else 'off'})

    def test_legacy_and_list(self):
        self.assertEqual(configured_keys({'GEMINI_API_KEY':' a '}), ('a',))
        self.assertEqual(configured_keys({'GEMINI_API_KEY':'unused','GEMINI_API_KEYS':' a, b, a, ,c '}), ('a','b','c'))

    def test_default_no_rotation(self):
        p = self.pool(False)
        seen = []
        def op(key):
            seen.append(key)
            raise ApiError(429)
        with self.assertRaises(ApiError): p.call(op)
        self.assertEqual(seen, ['key-a'])

    def test_sdk_rotation_and_sticky_selection(self):
        p = self.pool()
        clients = GeminiClients(p, lambda key: SimpleNamespace(key=key))
        seen=[]
        def op(client):
            seen.append(client.key)
            if client.key == 'key-a': raise ApiError(429)
            return 'ok'
        self.assertEqual(clients.call(op), 'ok')
        self.assertEqual(clients.call(op), 'ok')
        self.assertEqual(seen, ['key-a','key-b','key-b'])
        self.assertEqual(len(clients.clients),2)

    def test_rest_exhaustion_bounded(self):
        p = self.pool()
        seen=[]
        def op(key):
            seen.append(key)
            return SimpleNamespace(status_code=429)
        self.assertEqual(p.call(op).status_code,429)
        self.assertEqual(seen,['key-a','key-b','key-c'])
        self.assertEqual(p.active,'key-c')

    def test_nonquota_never_switches(self):
        for code in (400,401,403,404,500,503):
            p=self.pool()
            self.assertEqual(p.call(lambda _:SimpleNamespace(status_code=code)).status_code,code)
            self.assertEqual(p.active,'key-a')
            def op(_): raise ApiError(code)
            with self.assertRaises(ApiError): p.call(op)
            self.assertEqual(p.active,'key-a')

    def test_redaction(self):
        self.assertEqual(redact('key-a key-b AIzaabc123', ('key-a','key-b')), '[redacted] [redacted] [redacted]')


if __name__ == '__main__': unittest.main()

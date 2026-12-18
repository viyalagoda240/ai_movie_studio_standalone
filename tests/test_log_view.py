"""Run with python -m unittest discover -s tests -p test_log_view.py."""
import tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from studio.api import app

class LogViewTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name); self.log=self.root/'worker.log'
        p=patch('studio.api.get_dir',return_value=self.root); p.start(); self.addCleanup(p.stop)
        self.client=TestClient(app); self.url='/api/projects/proj_test/logs'
    def get(self,after=0):
        r=self.client.get(self.url,params={'after':after}); self.assertEqual(r.status_code,200); return r.json()
    def test_empty(self):
        self.assertEqual(self.get()['cursor'],0);self.assertEqual(self.get()['text'],'')
    def test_clear_then_append_unicode(self):
        old='Old සිංහල\n'; self.log.write_text(old,encoding='utf-8'); cursor=self.get()['cursor']
        self.assertEqual(cursor,len(old.encode())); self.assertEqual(self.get(cursor)['text'],'')
        with self.log.open('a',encoding='utf-8') as f:f.write('New entry\n')
        self.assertEqual(self.get(cursor)['text'],'New entry\n');self.assertEqual(self.get()['text'],old+'New entry\n')
        self.assertEqual(self.log.read_text(encoding='utf-8'),old+'New entry\n')
    def test_tail_limit(self):
        self.log.write_text('a'*25001); d=self.get(); self.assertEqual(len(d['text']),24000); self.assertTrue(d['limited']); self.assertEqual(d['cursor'],25001)
        self.assertFalse(self.get(25000)['limited'])
    def test_truncated(self):
        self.log.write_text('abc'); d=self.get(100);self.assertTrue(d['reset']);self.assertEqual(d['text'],'abc')
    def test_negative_cursor(self):
        self.assertEqual(self.client.get(self.url,params={'after':-1}).status_code,422)
    def test_ui_assets(self):
        r=self.client.get('/'); self.assertEqual(r.status_code,200)
        for x in ['copylog','clearlog','restorelog']:self.assertIn(f'id="{x}"',r.text)
        self.assertEqual(self.client.get('/static/app.js?v=015').status_code,200)

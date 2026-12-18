"""Server route regression checks; run with python -m unittest discover -s tests -p test_page_routes.py."""
import unittest
from fastapi.testclient import TestClient
from studio.api import app

class PageRoutes(unittest.TestCase):
    def test_pages_and_assets(self):
        c=TestClient(app)
        for path in ('/', '/projects', '/gemini', '/processing'):
            with self.subTest(path=path):
                r=c.get(path)
                self.assertEqual(r.status_code,200)
                for name in ('projects','gemini','processing'):
                    self.assertIn(f'data-page="{name}"',r.text)
                    self.assertIn(f'href="/{name}"',r.text)
                self.assertIn('id="processing-project"',r.text)
                self.assertIn('id="copylog"',r.text)
                self.assertIn('id="gemini-check"',r.text)
        self.assertEqual(c.get('/static/navigation.js?v=017').status_code,200)
        self.assertEqual(c.get('/not-a-page').status_code,404)
    def test_api_not_replaced_by_page(self):
        c=TestClient(app)
        r=c.get('/api/projects')
        self.assertEqual(r.status_code,200)
        self.assertIsInstance(r.json(),list)
        self.assertEqual(c.get('/processing',headers={'host':'evil.example'}).status_code,403)

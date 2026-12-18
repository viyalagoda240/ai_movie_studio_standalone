"""Isolated tests of the actual stage functions; no API requests or project I/O."""
import ast
import contextlib
import io
import pathlib
import types
import unittest

PATH = pathlib.Path(__file__).resolve().parents[1] / 'studio/stages/05_gemini_movie_analysis.py'
TREE = ast.parse(PATH.read_text(encoding='utf-8'))
NAMES = {'QuotaStop','NotReady','TransientBatchStop','ask_gemini','run_batch'}
CONSTANTS = {'TRANSIENT_SPLIT_DEPTH','TRANSIENT_MIN_SCENES','TRANSIENT_ATTEMPTS','MAX_RETRIES','RETRY_CODES'}
NODES = [n for n in TREE.body if getattr(n,'name',None) in NAMES or (isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id in CONSTANTS for t in n.targets))]
CODE = compile(ast.Module(body=NODES,type_ignores=[]),str(PATH),'exec')

class ApiError(Exception):
    def __init__(self,code): self.code=code
class ReadTimeout(Exception): pass
class ConnectError(Exception): pass

class Recovery(unittest.TestCase):
    def setUp(self):
        self.ns = dict(schema_i=0, SCHEMA_MODES=['json_schema','schema','none'], re=__import__('re'), MODEL='test',
                       is_invalid_credential=lambda e:False, is_daily_quota=lambda e:True,
                       parse_retry_delay=lambda e:None, random=types.SimpleNamespace(uniform=lambda a,b:0),
                       time=types.SimpleNamespace(sleep=lambda x:None), make_config=lambda *a:None,
                       USAGE=dict(requests=0,prompt=0,output=0,thoughts=0,total=0),
                       scene_by_id={},dialogue_by_id={},frames_sent={},pause=lambda:None,
                       apply_result=lambda data, ids, *args:{i:{'id':i} for i in ids})
        exec(CODE,self.ns)
        self.log=io.StringIO(); self.ctx=contextlib.redirect_stdout(self.log); self.ctx.__enter__()
        self.addCleanup(self.ctx.__exit__,None,None,None)
    def api(self, err, scene=True):
        calls=[]
        def call(fn, **kwargs): calls.append(1); raise err
        self.ns['CLIENTS']=types.SimpleNamespace(call=call)
        with self.assertRaises(self.ns['QuotaStop']) as cm:
            self.ns['ask_gemini']([], '', {}, 'test', scene_request=scene)
        return cm.exception,len(calls)
    def test_503_splits_after_three(self):
        e,n=self.api(ApiError(503)); self.assertIsInstance(e,self.ns['TransientBatchStop']); self.assertEqual(n,3)
    def test_504_splits_after_three(self):
        e,n=self.api(ApiError(504)); self.assertIsInstance(e,self.ns['TransientBatchStop']); self.assertEqual(n,3)
    def test_read_timeout_splits(self):
        e,n=self.api(ReadTimeout()); self.assertIsInstance(e,self.ns['TransientBatchStop']); self.assertEqual(n,3)
    def test_daily_quota_no_split(self):
        e,n=self.api(ApiError(429)); self.assertNotIsInstance(e,self.ns['TransientBatchStop']); self.assertEqual(n,1)
    def test_connect_error_no_split(self):
        e,n=self.api(ConnectError()); self.assertNotIsInstance(e,self.ns['TransientBatchStop']); self.assertEqual(n,6)
    def test_consolidation_unchanged(self):
        e,n=self.api(ApiError(503),False); self.assertNotIsInstance(e,self.ns['TransientBatchStop']); self.assertEqual(n,6)
    def test_recombine_all_ids(self):
        calls=[]
        def attempt(ids,st):
            calls.append(list(ids))
            if len(ids)>13: raise self.ns['TransientBatchStop']('503')
            return {},None,''
        self.ns['try_scenes']=attempt
        ids=list(range(51,76)); recs,log=self.ns['run_batch'](ids,{},3)
        self.assertEqual(sorted(recs),ids); self.assertEqual([len(x) for x in calls],[25,12,13]); self.assertIn('Recombined',self.log.getvalue())
    def test_persistent_outage_bounded(self):
        calls=[]
        def attempt(ids,st):
            calls.append(len(ids)); raise self.ns['TransientBatchStop']('503')
        self.ns['try_scenes']=attempt
        with self.assertRaises(self.ns['QuotaStop']): self.ns['run_batch'](list(range(51,76)),{},3)
        self.assertEqual(calls,[25,12,6])
    def test_quota_never_triggers_split(self):
        calls=[]
        def attempt(ids,st): calls.append(len(ids)); raise self.ns['QuotaStop']('429')
        self.ns['try_scenes']=attempt
        with self.assertRaises(self.ns['QuotaStop']): self.ns['run_batch'](list(range(51,76)),{},3)
        self.assertEqual(calls,[25])
    def test_small_batch_stops(self):
        def attempt(ids,st): raise self.ns['TransientBatchStop']('504')
        self.ns['try_scenes']=attempt
        with self.assertRaises(self.ns['QuotaStop']): self.ns['run_batch']([51,52,53],{},3)

if __name__=='__main__': unittest.main()

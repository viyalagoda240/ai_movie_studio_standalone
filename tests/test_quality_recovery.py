import ast
import json
from pathlib import Path
import unittest
from unittest.mock import Mock
from studio.quality_recovery import QualityValidationError, validate_quality, review_prompt
from test_script_recovery import ask_harness, ResponseValidationFailed, NotReady


def issue(n, text='Unsupported detail'):
    return {'segment_index': n, 'severity': 'medium', 'issue': text, 'suggested_fix': 'Check against evidence'}


def sample():
    return {'language':'si-LK','mode':'recap','segments':[
        {'sequence':i,'text':f'Narration {i}','event_orders':[i+100]} for i in range(1,9)],
        'evidence':{'events':[{'event_order':i+100,'scene_ids':[i+200]} for i in range(1,9)],
                    'scenes':[{'scene_id':i+200} for i in range(1,9)],
                    'characters':[{'id':'C01'}], 'overview_uncertainties':['uncertain']}}


def review_harness(outcomes):
    p=Path(__file__).resolve().parents[1]/'studio/stages/06_drafts.py'
    node=next(n for n in ast.parse(p.read_text()).body if isinstance(n,ast.FunctionDef) and n.name=='review_issues')
    replies=iter(outcomes); calls=[]
    def request(prompt,schema,check,**kw):
        body=json.loads(prompt.rsplit('\n',1)[1]); calls.append(body)
        item=next(replies)
        if isinstance(item, Exception): raise item
        check(item)
        return item
    ns=dict(MODE='recap', SPOILER_POLICY='full spoilers', evidence_for=lambda p: sample()['evidence'], PROMPTS={'script_quality_v1.md':'Audit'}, QUALITY_SCHEMA={}, ask_json=request, validate_quality=validate_quality, review_prompt=review_prompt, ResponseValidationFailed=ResponseValidationFailed, check_quality=lambda d,n: validate_quality(d,range(1,n+1)))
    exec(compile(ast.Module(body=[node],type_ignores=[]),str(p),'exec'),ns)
    return lambda: ns['review_issues']('si-LK',3,{},sample()),calls


class QualityTests(unittest.TestCase):
    def test_valid_or_empty(self):
        validate_quality({'issues':[issue(1),issue(8)]},range(1,9))
        validate_quality({'issues':[]},range(1,9))

    def test_bad_index(self):
        for bad in (0,9,101,True):
            with self.assertRaisesRegex(QualityValidationError,'outside allowed'):
                validate_quality({'issues':[issue(bad)]},range(1,9))

    def test_blank_description(self):
        with self.assertRaisesRegex(QualityValidationError,'description is empty'):
            validate_quality({'issues':[issue(3,'  ')]},range(1,9))

    def test_subset_not_renumbered(self):
        body=json.loads(review_prompt('Audit',sample(),range(5,9)).rsplit('\n',1)[1])
        self.assertEqual([s['segment_index'] for s in body['segments']],[5,6,7,8])
        self.assertEqual([s['scene_id'] for s in body['evidence']['scenes']],[205,206,207,208])
        self.assertEqual(body['evidence']['events'],sample()['evidence']['events'])
        self.assertEqual(body['evidence']['characters'],sample()['evidence']['characters'])
        self.assertEqual(len(body['other_segments_context_only']),4)
        with self.assertRaises(QualityValidationError): validate_quality({'issues':[issue(1)]},range(5,9))

    def test_repair_diagnostic(self):
        ask,sent,_=ask_harness([json.dumps({'issues':[issue(42)]}),json.dumps({'issues':[issue(2)]})])
        result=ask('Review',{},lambda x:validate_quality(x,range(1,9)))
        self.assertEqual(result['issues'][0]['segment_index'],2)
        self.assertIn('outside allowed indices',sent[1])

    def test_validation_exhaustion_distinct(self):
        ask,_,_=ask_harness([json.dumps({'issues':[issue(42)]})]*3)
        with self.assertRaises(ResponseValidationFailed):
            ask('Review',{},lambda x:validate_quality(x,range(1,9)))

    def test_whole_review_success(self):
        run,calls=review_harness([{'issues':[issue(7)]}])
        self.assertEqual(run(),[issue(7)])
        self.assertEqual(len(calls),1)

    def test_split_and_merge(self):
        run,calls=review_harness([ResponseValidationFailed('invalid'),{'issues':[issue(2)]},{'issues':[issue(7)]}])
        self.assertEqual(run(),[issue(2),issue(7)])
        self.assertEqual([c['allowed_segment_indices'] for c in calls],[list(range(1,9)),[1,2,3,4],[5,6,7,8]])

    def test_no_split_for_quota(self):
        run,calls=review_harness([NotReady('quota exhausted')])
        with self.assertRaisesRegex(NotReady,'quota'): run()
        self.assertEqual(len(calls),1)

    def test_split_failure_not_false_pass(self):
        run,calls=review_harness([ResponseValidationFailed('invalid'),{'issues':[issue(2)]},ResponseValidationFailed('still invalid')])
        with self.assertRaises(ResponseValidationFailed): run()
        self.assertEqual(len(calls),3)

if __name__=='__main__': unittest.main()

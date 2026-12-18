import ast
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock
from jsonschema import validate, ValidationError
from studio.script_recovery import compact_request, daily_quota, retry_delay
from studio.quality_recovery import QualityValidationError


class NotReady(RuntimeError):
    pass


class ResponseValidationFailed(NotReady):
    pass


class APIError(Exception):
    def __init__(self, code, message='failure'):
        self.code = code
        super().__init__(message)


def sample_prompt():
    evidence = {'events': [{'event_order': 1, 'description': 'first event', 'scene_ids': list(range(1, 11))},
                           {'event_order': 2, 'description': 'second event', 'scene_ids': list(range(11, 21))}],
                'scenes': [{'scene_id': i, 'visual_description': 'detailed note ' * 100, 'very_dark_frame': i % 2 == 0} for i in range(1, 22)],
                'characters': [{'id': 'C01', 'name': 'A'}], 'overview_uncertainties': ['uncertain identity']}
    return 'Narration instructions\n' + json.dumps({'part': {'event_orders': [1, 2]}, 'evidence': evidence}, separators=(',', ':'))


def body(p):
    return json.loads(p.rsplit('\n', 1)[1])


def ask_harness(results):
    # Execute the actual stage function in isolation without invoking top-level movie processing.
    path = Path(__file__).resolve().parents[1] / 'studio/stages/06_drafts.py'
    node = next(x for x in ast.parse(path.read_text(encoding='utf-8')).body if isinstance(x, ast.FunctionDef) and x.name == 'ask_json')
    captured = []
    outcomes = iter(results)
    def generate_content(**kw):
        captured.append(kw['contents'])
        item = next(outcomes)
        if isinstance(item, Exception):
            raise item
        return SimpleNamespace(text=item, usage_metadata=None)
    client = SimpleNamespace(models=SimpleNamespace(generate_content=generate_content))
    ns = dict(json=json, validate=validate, ValidationError=ValidationError, NotReady=NotReady,
              compact_request=compact_request, daily_quota=daily_quota, retry_delay=retry_delay,
              QualityValidationError=QualityValidationError, ResponseValidationFailed=ResponseValidationFailed,
              status_code=lambda e: getattr(e, 'code', None), REQUEST_DELAY_SECONDS=4, MAX_RETRIES=3,
              MAX_OUTPUT_TOKENS=16000, MODEL='test-model', POOL=SimpleNamespace(label='KEY_01'),
              CLIENTS=SimpleNamespace(call=lambda fn, **kw: fn(client)),
              types=SimpleNamespace(GenerateContentConfig=lambda **kw: kw), time=SimpleNamespace(sleep=Mock()), USAGE={'requests': 0})
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(path), 'exec'), ns)
    return ns['ask_json'], captured, ns['time'].sleep


class RecoveryTests(unittest.TestCase):
    def test_all_events_and_character_records_preserved(self):
        full = sample_prompt(); small = compact_request(full)
        old, new = body(full), body(small)
        for key in ['events', 'characters', 'overview_uncertainties']:
            self.assertEqual(old['evidence'][key], new['evidence'][key])
        self.assertEqual(old['part'], new['part'])
        self.assertLess(len(small), len(full))
        self.assertEqual({x['scene_id'] for x in new['evidence']['scenes']} & {1, 10, 11, 20, 21}, {1, 10, 11, 20, 21})
        self.assertEqual(new['evidence']['scene_note_sampling']['event_risk_counts'][0]['uncertain_or_dark_notes'], 5)

    def test_non_evidence_prompt_untouched(self):
        self.assertIsNone(compact_request('Plan\n{"events":[]}'))

    def test_transient_retry_compacts_without_repair(self):
        ask, sent, sleep = ask_harness([APIError(503), '{"ok":true}'])
        self.assertEqual(ask(sample_prompt(), {'type':'object'}, lambda x: None), {'ok': True})
        self.assertLess(len(sent[1]), len(sent[0]))
        self.assertNotIn('Repair the previous response:', sent[1])
        sleep.assert_any_call(10)

    def test_validation_retry_has_repair(self):
        ask, sent, _ = ask_harness(['invalid json', '{"ok":true}'])
        ask(sample_prompt(), {'type':'object'}, lambda x: None)
        self.assertIn('Repair the previous response:', sent[1])

    def test_daily_quota_stops(self):
        ask, sent, _ = ask_harness([APIError(429, 'daily quota per day')])
        with self.assertRaisesRegex(NotReady, 'daily quota'):
            ask(sample_prompt(), {}, lambda x: None)
        self.assertEqual(len(sent), 1)

    def test_temporary_quota_honors_retry_delay(self):
        ask, sent, sleep = ask_harness([APIError(429, 'retry in 80s'), '{}'])
        ask(sample_prompt(), {}, lambda x: None)
        self.assertEqual(sent[0], sent[1])
        sleep.assert_any_call(80)

    def test_persistent_server_error_stops_after_three(self):
        ask, sent, _ = ask_harness([APIError(503), APIError(504), APIError(503)])
        with self.assertRaisesRegex(NotReady, 'HTTP 503'):
            ask(sample_prompt(), {}, lambda x: None)
        self.assertEqual(len(sent), 3)

    def test_long_provider_cooldown_stops(self):
        ask, sent, _ = ask_harness([APIError(429, 'retry in 180s')])
        with self.assertRaisesRegex(NotReady, 'longer cooldown'):
            ask(sample_prompt(), {}, lambda x: None)
        self.assertEqual(len(sent), 1)

    def test_bad_request_stops(self):
        ask, sent, _ = ask_harness([APIError(400)])
        with self.assertRaisesRegex(NotReady, '400'):
            ask(sample_prompt(), {}, lambda x: None)
        self.assertEqual(len(sent), 1)

    def test_logs_no_raw_provider_error(self):
        import io
        from contextlib import redirect_stdout
        ask, _, _ = ask_harness([APIError(503, 'PRIVATE_PROVIDER_BODY'), '{}'])
        out = io.StringIO()
        with redirect_stdout(out):
            ask(sample_prompt(), {}, lambda x: None)
        self.assertNotIn('PRIVATE_PROVIDER_BODY', out.getvalue())
        self.assertIn('HTTP 503', out.getvalue())

if __name__ == '__main__':
    unittest.main()

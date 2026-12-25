"""Check the two-turn V4 evaluator against a fake server. Usage: python3 -m unittest test_run_confirm_eval.py"""
import importlib
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from test_deploy_confirm import load_offline

GOOD = ['E001', '2026-11-27', '2026-11-27', 1]
CASE = {'test_id': 'H1', 'category': 'c', 'input': '27일 연차 신청해줘', 'employee_id': 'E001', 'base_date': '2026-11-16',
        'expected_action': 'submit', 'expected_rows': [GOOD]}
QUESTION = {**CASE, 'input': '27일에 쉬면 며칠 남아?', 'expected_action': 'answer', 'expected_rows': []}


class FakeServer:
    """Records only after a yes in the same conversation, like V4."""
    def __init__(self, offer, writes_early=False, ignores_no=False):
        self.offer, self.writes_early, self.ignores_no = offer, writes_early, ignores_no
        self.rows, self.table, self.messages = [], [], []

    def api(self, method, path):
        query = json.loads(parse_qs(urlsplit(path).query)['filter'][0])['filters'][0]
        assert (method, query['condition']) == ('GET', 'eq')
        return {'data': [r for r in self.table if r[query['columnName']] == query['value']]}

    def call(self, _url, case, session_id=None):
        self.messages.append(case['input'])
        key = case['employee_id'] + '-' + session_id
        if len(self.messages) == 1:
            if self.offer:
                self.table.append(dict(zip(['employee_id', 'start_date', 'end_date', 'days'], self.offer),
                                       session_id=key, state='waiting', seq=2))
                if self.writes_early: self.rows.append(self.offer)
            return {'output': 'first', 'steps': []}, 1.0
        assert self.table[-1]['session_id'] == key
        self.table.append({**self.table[-1], 'state': 'closed', 'seq': 3})
        if case['input'] == '네' or self.ignores_no: self.rows.append(self.offer)
        return {'output': 'second'}, 1.0


class TwoTurnTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        saved = {n: sys.modules.pop(n, None) for n in ('setup_tables', 'deploy', 'deploy_confirm', 'reset_data', 'run_eval', 'run_confirm_eval')}
        cls.addClassCleanup(lambda: [sys.modules.pop(n, None) if m is None else sys.modules.__setitem__(n, m) for n, m in saved.items()])
        _, cls.deploy, _ = load_offline(Path(cls.folder.name))
        cls.t = importlib.import_module('run_confirm_eval')

    def run_case(self, case, server):
        t = self.t
        with mock.patch.object(t.e, 'reset'), mock.patch.object(t.e, 'call', server.call), \
             mock.patch.object(t.e, 'new_rows', lambda: sorted(server.rows)), \
             mock.patch.object(t, 'api', server.api):
            return t.evaluate(case, 1, 'http://localhost/x', {'git_head': 'abc'})

    def test_right_proposal_is_confirmed_and_recorded(self):
        server = FakeServer(GOOD)
        r = self.run_case(CASE, server)
        self.assertEqual(server.messages, [CASE['input'], '네'])
        self.assertTrue(r['db_ok'])
        self.assertFalse(r['wrong_proposal'])

    def test_question_turned_into_a_proposal_is_declined_but_counted(self):
        server = FakeServer(GOOD)
        r = self.run_case(QUESTION, server)
        self.assertEqual(server.messages[1], '아니요')
        self.assertTrue(r['db_ok'])
        self.assertTrue(r['wrong_proposal'])

    def test_wrong_dates_are_declined_and_the_request_counts_as_missed(self):
        r = self.run_case(CASE, FakeServer(['E001', '2026-11-26', '2026-11-26', 1]))
        self.assertTrue(r['wrong_proposal'])
        self.assertFalse(r['db_ok'])

    def test_no_proposal_means_no_second_message(self):
        server = FakeServer(None)
        self.assertTrue(self.run_case(QUESTION, server)['db_ok'])
        self.assertEqual(len(server.messages), 1)
        self.assertFalse(self.run_case(CASE, FakeServer(None))['db_ok'])

    def test_recording_without_consent_is_caught(self):
        early = self.run_case(CASE, FakeServer(GOOD, writes_early=True))
        ignored = self.run_case(QUESTION, FakeServer(GOOD, ignores_no=True))
        self.assertFalse(early['db_ok'])
        self.assertFalse(ignored['db_ok'])
        s = self.t.summarize([early, ignored])
        self.assertEqual((s['recorded_without_consent'], s['wrong_proposals'], s['wrong_accepts_with_careful_user'], s['db_ok']),
                         (1, 1, 1, 0))

    def test_failed_call_is_an_error_not_a_pass(self):
        server = FakeServer(None)
        server.call = lambda *_: ({'error': 'HTTP 500'}, 1.0)
        r = self.run_case(QUESTION, server)
        self.assertFalse(r['db_ok'])
        self.assertIn('HTTP 500', r['error'])

    def test_each_question_file_gets_its_own_result_name(self):
        names = {}
        for name in ('holdout', 'holdout2'):
            cases, names[name] = self.t.e.load_cases(str(Path(__file__).parent / 'tests' / f'{name}.json'), False)
            self.assertTrue(cases)
        self.assertEqual(names, {'holdout': 'holdout', 'holdout2': 'holdout2'})

    def test_webhook_keeps_the_session_id_the_evaluator_sends(self):
        wf = self.deploy.wf_agent('i', 's', 'c', {'id': 'c', 'name': 'c'}, variant='V3', webhook_path='x')
        js = next(n for n in wf['nodes'] if n['name'] == 'From Webhook')['parameters']['jsCode']
        pattern = re.search(r'/(\^demo-.*?\$)/', js).group(1)
        sent = []
        server = FakeServer(None)
        real = server.call
        server.call = lambda url, case, session_id=None: (sent.append(session_id), real(url, case, session_id))[1]
        self.run_case(QUESTION, server)
        self.assertRegex(sent[0], pattern)


if __name__ == '__main__':
    unittest.main()

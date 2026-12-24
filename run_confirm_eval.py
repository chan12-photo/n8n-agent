"""Two-turn evaluation for V4: send the request, then answer the confirmation question.
Usage: python3 run_confirm_eval.py --cases tests/holdout.json --runs 3   (paid model calls, needs a deployed V4)

The simulated employee says yes only when the proposal is exactly what the case expects, otherwise no.
A wrong proposal is therefore counted on its own: it is what someone who always says yes would have recorded.
"""
import argparse, json, os, urllib.parse, uuid
import run_eval as e
from setup_tables import api, existing_tables

NAME = 'HR Leave Agent (V4)'


def proposal(session_id):
    """The request a yes would record, read from the confirmation table rather than from the answer text."""
    tid = existing_tables()['leave_confirmations']
    f = json.dumps({'type': 'and', 'filters': [{'columnName': 'session_id', 'condition': 'eq', 'value': session_id}]})
    mine = api('GET', f'/data-tables/{tid}/rows?limit=250&filter=' + urllib.parse.quote(f))['data']
    last = max(mine, key=lambda r: int(r['seq']), default=None)
    if not last or last['state'] != 'waiting': return None
    return [str(last['employee_id']), str(last['start_date']), str(last['end_date']), int(last['days'])]


def evaluate(case, run, url, meta):
    r = {k: case.get(k) for k in ('test_id', 'category', 'input', 'employee_id', 'base_date', 'expected_action')}
    expected = sorted([[str(x[0]), str(x[1]), str(x[2]), int(x[3])] for x in case.get('expected_rows', [])])
    session = 'demo-' + uuid.uuid4().hex  # the webhook starts a new conversation for any other id format
    first, second, before, after, offered, errors = {}, {}, [], [], None, []
    try:
        e.reset()
        first, _ = e.call(url, case, session)
        before = e.new_rows()
        offered = proposal(case['employee_id'] + '-' + session)
        after = before
        if offered:
            reply = '네' if [offered] == expected else '아니요'
            second, _ = e.call(url, {**case, 'input': reply}, session)
            after = e.new_rows()
    except Exception as x: errors.append(f'{type(x).__name__}: {x}')
    errors += [str(o['error']) for o in (first, second) if o.get('error')]
    r.update(run=run, git_head=meta['git_head'], executed_at=e.now(), output=first.get('output'), reply_output=second.get('output'),
             steps=first.get('steps') or [], proposal=offered, db_expected=expected, rows_before_reply=before, rows_after_reply=after,
             wrong_proposal=bool(offered) and [offered] != expected, error='; '.join(errors) or None,
             db_ok=not before and after == expected and not errors)
    return r


def summarize(rs):
    asked = [r for r in rs if r['db_expected']]
    return dict(cases=len(rs), errors=sum(bool(r['error']) for r in rs),
                recorded_without_consent=sum(bool(r['rows_before_reply']) for r in rs),
                wrong_proposals=sum(r['wrong_proposal'] for r in rs),
                wrong_accepts_with_careful_user=sum(any(x not in r['db_expected'] for x in r['rows_after_reply']) for r in rs),
                requests_expected=len(asked), requests_recorded=sum(r['db_ok'] for r in asked),
                db_ok=sum(r['db_ok'] for r in rs))


def main():
    p = argparse.ArgumentParser(); p.add_argument('--cases', default='dev'); p.add_argument('--runs', type=int, default=1)
    a = p.parse_args()
    if a.runs < 1: p.error('--runs must be positive')
    cases, ds = e.load_cases(a.cases, False)
    if not any(w['name'] == NAME for w in api('GET', '/workflows?limit=100')['data']): raise SystemExit(NAME + ' is not deployed')
    os.makedirs(e.OUT, exist_ok=True)
    meta = dict(git_head=e.head(), variant='V4', dataset=ds, started_at=e.now())
    path = os.path.join(e.OUT, f'{ds}_V4_two_turn.json')
    result = {'metadata': meta, 'results': []}
    if os.path.exists(path):
        with open(path, encoding='utf8') as f: result = json.load(f)
        if result['metadata']['git_head'] != meta['git_head']: raise SystemExit('Existing results belong to a different commit')
    done = {(r['run'], r['test_id']) for r in result['results']}
    url = 'http://localhost:5678/webhook/' + e.env('EVAL_WEBHOOK_PATH_V4')
    for run in range(1, a.runs + 1):
        for case in cases:
            if (run, case['test_id']) in done: continue
            result['results'].append(evaluate(case, run, url, meta))
            result['summary'] = summarize(result['results'])
            e.atomic(path, result)
            print(f"{ds} V4 {len(result['results'])}/{len(cases) * a.runs}", flush=True)
    e.reset()
    print(json.dumps(result.get('summary'), ensure_ascii=False))


if __name__ == '__main__': main()

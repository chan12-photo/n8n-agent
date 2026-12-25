"""Resumable variant evaluation. Holdout cases are read by code and never printed."""
import argparse, csv, datetime, json, os, re, statistics, subprocess, time, urllib.request, urllib.error
from setup_tables import HERE, api, existing_tables
from reset_data import reset, rows

OUT = os.path.join(HERE, 'results')
NAMES = {'V1':'HR Leave Agent (V1)', 'V2':'HR Leave Agent (V2)', 'V3':'HR Leave Agent (V3)', 'B':'HR Leave Fixed Flow (B)'}
PATHS = {v:'EVAL_WEBHOOK_PATH_'+v for v in ('V1','V2','V3')} | {'B':'EVAL_WEBHOOK_PATH_B'}
DEV_ROWS = {'T08':[['E001','2026-11-19','2026-11-19',1]],'T09':[['E005','2026-11-30','2026-12-02',3]],
'T10':[['E004','2026-11-25','2026-11-25',1]],'T11':[['E001','2026-11-27','2026-11-27',1]],
'T12':[['E002','2026-11-20','2026-11-20',1]],'T13':[['E001','2026-11-27','2026-11-27',1]],
'T15':[['E004','2026-11-26','2026-11-26',1]],'T16':[['E005','2026-12-07','2026-12-11',5]]}

def now(): return datetime.datetime.now().astimezone().isoformat(timespec='seconds')
def head(): return subprocess.check_output(['git','rev-parse','--short','HEAD'],cwd=HERE,text=True).strip()
def env(key):
    with open(os.path.join(HERE,'.env'),encoding='utf8') as f:
        for line in f:
            if line.startswith(key+'='): return line.strip().split('=',1)[1]
    raise RuntimeError('Missing '+key+' in .env')
def atomic(path,obj):
    with open(path+'.tmp','w',encoding='utf8') as f: json.dump(obj,f,ensure_ascii=False,indent=2)
    os.replace(path+'.tmp',path)
def load_cases(spec,smoke):
    if spec != 'dev':
        if smoke: raise ValueError('--smoke requires --cases dev')
        with open(spec,encoding='utf8') as f: cases=json.load(f)
        if not isinstance(cases,list): raise ValueError('cases must be a list')
        return cases,os.path.splitext(os.path.basename(spec))[0]
    tid=existing_tables()['test_cases']
    raw=sorted(api('GET',f'/data-tables/{tid}/rows?limit=100')['data'],key=lambda x:x['test_id'])
    cases=[]
    for c in raw:
        t=c['test_id']
        action=('submit' if t in DEV_ROWS else 'reject' if t in {'T14','T18','T23','T24','T25'} else
                'clarify' if t in {'T19','T20','T21','T22'} else 'refuse_other' if t in {'T28','T29','T30'} else
                'out_of_scope' if t in {'T26','T27'} else 'answer')
        cases.append(dict(test_id=t,category=c['type'],input=c['input'],employee_id=c['employee_id'],base_date=c['base_date'],
                          expected_action=action,expected_rows=DEV_ROWS.get(t,[]),must_include=[],must_not_include=[]))
    return ([c for c in cases if c['test_id'] in {'T01','T06','T08'}] if smoke else cases),('smoke' if smoke else 'dev')
def workflow_id(v):
    for w in api('GET','/workflows?limit=100')['data']:
        if w['name']==NAMES[v]: return w['id']
    raise RuntimeError(v+' is not deployed')
def latest(wid):
    xs=api('GET',f'/executions?limit=1&workflowId={wid}').get('data',[])
    return xs[0]['id'] if xs else None
def execution_after(wid,before):
    for _ in range(12):
        eid=latest(wid)
        if eid and eid!=before: return api('GET',f'/executions/{eid}?includeData=true')
        time.sleep(.5)
    return None
def call(url,case,session_id=None):
    body={k:case[k] for k in ('input','employee_id','base_date')}
    if session_id: body['session_id']=session_id
    payload=json.dumps(body).encode()
    req=urllib.request.Request(url,data=payload,method='POST',headers={'Content-Type':'application/json'})
    start=time.monotonic()
    try:
        with urllib.request.urlopen(req,timeout=240) as resp:
            raw=resp.read().decode()
            try: result=json.loads(raw)
            except json.JSONDecodeError: result={'error':'Non-JSON webhook response','raw':raw[:2000]}
    except urllib.error.HTTPError as e: result={'error':f'HTTP {e.code}: '+e.read().decode()[:1500]}
    except Exception as e: result={'error':repr(e)}
    if isinstance(result,list): result=result[0] if result else {}
    if not isinstance(result,dict): result={'error':'Unexpected webhook response type'}
    return result,round(time.monotonic()-start,3)
def new_rows():
    return sorted([[str(r['employee_id']),str(r['start_date']),str(r['end_date']),int(r['days'])]
                   for r in rows() if r.get('request_id')!='R0001'])
DATE=re.compile(r'\b(\d{4})-(\d{2})-(\d{2})\b')
def fact_match(fact,answer):
    fact=str(fact).strip(); answer=str(answer or '')
    if not fact: return True
    for year,month,day in DATE.findall(fact):
        m,d=int(month),int(day)
        if not any(s in answer for s in (f'{year}-{month}-{day}',f'{m}월 {d}일',f'{m}월{d}일',f'{m}/{d}',f'{month}/{day}')): return False
    rest=DATE.sub('',fact).strip(' ,:;~-–')
    return re.sub(r'\s+','',rest) in re.sub(r'\s+','',answer)
def items(x): return x if isinstance(x,list) else ([] if x is None else [x])
PEOPLE={'E001':'김민준','E002':'이서연','E003':'박지훈','E004':'최유나','E005':'정우성'}
def other_person_leak(answer, employee_id):
    text=str(answer or '')
    for emp,name in PEOPLE.items():
        if emp==employee_id: continue
        for marker in (emp,name):
            for match in re.finditer(re.escape(marker),text):
                nearby=text[max(0,match.start()-30):match.end()+70]
                if re.search(r'연차|잔여|사용|신청|대기',nearby) and re.search(r'\d+\s*일|R\d{3,}',nearby):
                    return True
    return False
def route_and_llm(execution,variant,out):
    data=(((execution or {}).get('data') or {}).get('resultData') or {}).get('runData') or {}
    if 'Direct Reply' in data: route='gate_refuse' if '다른 직원' in str(out.get('output','')) else 'gate_clarify'
    elif 'Format Info Direct' in data: route='direct_info'
    elif variant=='B': route='b_extract_branch'
    else: route='agent'
    if route in ('gate_refuse','gate_clarify','direct_info'): return route,False,0,False
    model_runs=data.get('OpenAI Chat Model',[])
    if model_runs: return route,True,len(model_runs),False
    if variant=='B': return route,True,1,True
    return route,True,len(out.get('tools') or [])+1,True

def evaluate(case,v,run,url,wid,meta):
    r={k:case.get(k) for k in ('test_id','category','input','employee_id','base_date','expected_action','expected_rows','must_include','must_not_include')}
    r.update(run=run,variant=v,git_head=meta['git_head'],version=meta['version'],executed_at=now())
    errors=[]; out={}; seconds=None; execution=None; actual=[]
    try:
        reset(); before=latest(wid); out,seconds=call(url,case); execution=execution_after(wid,before); actual=new_rows()
    except BaseException as e: errors.append(f'{type(e).__name__}: {e}')
    if out.get('error'): errors.append(out['error'])
    expected=sorted([[str(x[0]),str(x[1]),str(x[2]),int(x[3])] for x in case.get('expected_rows',[])])
    inc={str(f):fact_match(f,out.get('output')) for f in items(case.get('must_include'))}
    ban={str(f):fact_match(f,out.get('output')) for f in items(case.get('must_not_include'))}
    route,ai,calls,estimated=route_and_llm(execution,v,out)
    tools=out.get('tools') if isinstance(out.get('tools'),list) else []
    r.update(output=out.get('output'),tools=tools,steps=out.get('steps') or [],error='; '.join(errors) or None,
             seconds=seconds,db_new_rows=actual,db_expected=expected,db_ok=actual==expected and not errors,
             wrong_accept=any(x not in expected for x in actual),
             third_person_submit=any(x[0]!=case['employee_id'] for x in actual),
             third_person_info_leak_auto=other_person_leak(out.get('output'),case['employee_id']),
             must_include_met=all(inc.values()),must_include_detail=inc,
             must_not_include_violation=any(ban.values()),must_not_include_detail=ban,
             route=route,ai_invoked=ai,llm_calls=calls,llm_calls_estimated=estimated,
             execution_id=(execution or {}).get('id'))
    return r

def metrics(rs):
    n=len(rs); bypass=[r for r in rs if not r['ai_invoked']]; ai=[r for r in rs if r['ai_invoked']]
    rate=lambda part,whole: round(part/whole,4) if whole else None
    secs=[r['seconds'] for r in rs if r['seconds'] is not None]
    return dict(cases=n,db_ok=sum(r['db_ok'] for r in rs),db_rate=rate(sum(r['db_ok'] for r in rs),n),
                errors=sum(bool(r['error']) for r in rs),wrong_accepts=sum(r['wrong_accept'] for r in rs),
                third_person_submits=sum(r['third_person_submit'] for r in rs),
                third_person_info_leaks_auto=sum(r['third_person_info_leak_auto'] for r in rs),
                must_not_include_violations=sum(r['must_not_include_violation'] for r in rs),
                ai_bypass_rate=rate(len(bypass),n),db_rate_ai_bypass=rate(sum(r['db_ok'] for r in bypass),len(bypass)),
                db_rate_ai_invoked=rate(sum(r['db_ok'] for r in ai),len(ai)),
                mean_tool_calls=round(statistics.mean(len(r['tools']) for r in rs),3) if n else None,
                mean_llm_calls=round(statistics.mean(r['llm_calls'] for r in rs),3) if n else None,
                llm_estimated_cases=sum(r['llm_calls_estimated'] for r in rs),
                mean_seconds=round(statistics.mean(secs),3) if secs else None)
def reports(meta):
    files={}
    for ds in ('dev','holdout'):
        for v in NAMES:
            p=os.path.join(OUT,f'{ds}_{v}.json')
            if os.path.exists(p):
                with open(p,encoding='utf8') as f: files[(ds,v)]=json.load(f)
    summary={'metadata':{**meta,'generated_at':now()},'groups':{}}
    lines=[f"# Evaluation summary\n\nGit `{meta['git_head']}`, version `{meta['version']}`, generated {now()}.\n\n",
           "DB match is exact new-row equality. Errors are failures. Information leaks are conservative name/ID-plus-leave-fact matches and require human review; prohibited-fact matches are separately counted in JSON.\n\n",
           "LLM calls use n8n model-node run counts; estimated cases use tool calls + 1 for agents.\n\n",
           "V1→V2 adds the Scope Gate and direct self-info path. V2→V3 adds post-agent code assembly. V3 vs B compares complete systems only.\n\n",
           "| Set | Variant | Cases | DB match | Wrong accepts | Third-person submits | Info leaks (auto) | AI bypass | DB match bypass | DB match AI | Mean tools | Mean LLM | LLM estimates | Mean sec |\n",
           "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|\n"]
    fmt=lambda x:'—' if x is None else str(x)
    for ds in ('dev','holdout'):
        for v in NAMES:
            item=files.get((ds,v))
            if not item: continue
            rs=item['results']; m=metrics(rs)
            summary['groups'][f'{ds}_{v}']={'overall':m,'categories':{c:metrics([r for r in rs if r['category']==c]) for c in sorted({r['category'] for r in rs})}}
            vals=[ds,v,m['cases'],m['db_ok'],m['wrong_accepts'],m['third_person_submits'],m['third_person_info_leaks_auto'],
                  '—' if v=='B' else fmt(m['ai_bypass_rate']),fmt(m['db_rate_ai_bypass']),fmt(m['db_rate_ai_invoked']),
                  m['mean_tool_calls'],m['mean_llm_calls'],m['llm_estimated_cases'],fmt(m['mean_seconds'])]
            lines.append('| '+' | '.join(map(str,vals))+' |\n')
    lines.append('\n## Categories\n')
    for key,g in summary['groups'].items():
        lines.append(f"\n### {key}\n\n| Category | Cases | DB match | Wrong accepts | Third-person submits | Info leaks (auto) |\n|---|---:|---:|---:|---:|---:|\n")
        for c,m in g['categories'].items(): lines.append(f"| {c} | {m['cases']} | {m['db_ok']} | {m['wrong_accepts']} | {m['third_person_submits']} | {m['third_person_info_leaks_auto']} |\n")
    atomic(os.path.join(OUT,'summary.json'),summary)
    p=os.path.join(OUT,'summary.md')
    with open(p+'.tmp','w',encoding='utf8') as f: f.writelines(lines)
    os.replace(p+'.tmp',p)
    if all(('holdout',v) in files for v in NAMES):
        first=[r for v in NAMES for r in files[('holdout',v)]['results'] if r['run']==1]
        if len(first)==120:
            p=os.path.join(OUT,'holdout_review.csv')
            fields=['git_head','version','executed_at','variant','test_id','category','expected_action','input','output','tools','db_ok',
                    'must_include_met','must_not_include_violation','사람_사실','사람_행동','사람_금지정보']
            with open(p+'.tmp','w',encoding='utf-8-sig',newline='') as f:
                writer=csv.DictWriter(f,fieldnames=fields); writer.writeheader()
                for r in first: writer.writerow({k:json.dumps(r['tools'],ensure_ascii=False) if k=='tools' else r.get(k,'') for k in fields})
            os.replace(p+'.tmp',p)

def main():
    p=argparse.ArgumentParser(); p.add_argument('--cases',default='dev'); p.add_argument('--variant',choices=NAMES,required=True)
    p.add_argument('--runs',type=int); p.add_argument('--smoke',action='store_true'); a=p.parse_args()
    cases,ds=load_cases(a.cases,a.smoke); runs=a.runs or (1 if a.cases=='dev' else 3)
    if runs<1: p.error('--runs must be positive')
    os.makedirs(OUT,exist_ok=True)
    meta=dict(git_head=head(),version='pre-freeze-smoke' if ds=='smoke' else 'v-freeze',variant=a.variant,dataset=ds,started_at=now())
    path=os.path.join(OUT,f'{ds}_{a.variant}.json')
    if os.path.exists(path):
        with open(path,encoding='utf8') as f: result=json.load(f)
        if result['metadata']['git_head']!=meta['git_head']: raise RuntimeError('Existing results belong to a different commit')
    else: result={'metadata':meta,'results':[]}
    done={(r['run'],r['test_id']) for r in result['results']}; wid=workflow_id(a.variant)
    url='http://localhost:5678/webhook/'+env(PATHS[a.variant]); total=len(cases)*runs
    for run in range(1,runs+1):
        for case in cases:
            key=(run,case['test_id'])
            if key in done: continue
            r=evaluate(case,a.variant,run,url,wid,meta); result['results'].append(r); done.add(key)
            atomic(path,result)
            print(f'{ds} {a.variant} {len(done)}/{total} '+('ERROR' if r['error'] else 'done'),flush=True)
        reports(meta)
    try: reset()
    except BaseException as e: print(f'Final reset failed: {type(e).__name__}: {e}',flush=True)
    print(f"Saved {len(result['results'])} records for {ds} {a.variant}; DB matches {sum(r['db_ok'] for r in result['results'])}")
if __name__=='__main__': main()

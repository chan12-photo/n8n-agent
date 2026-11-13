"""Compare variant definitions with the v-base A definition without reading holdout cases."""
import hashlib, json, os, subprocess, secrets
import deploy
from setup_tables import HERE

def canonical(wf):
    wf=json.loads(json.dumps(wf))
    wf.pop('name',None)
    for node in wf['nodes']:
        node.pop('id',None)
        node.pop('webhookId',None)
        params=node.get('parameters',{})
        if node['type']=='n8n-nodes-base.webhook': params.pop('path',None)
        if node['type']=='n8n-nodes-base.if':
            for c in params.get('conditions',{}).get('conditions',[]): c.pop('id',None)
    return wf

def main():
    have=deploy.all_workflows(); names=['HR Tool - get_my_info','HR Tool - submit_request','HR Tool - count_workdays']
    ids=[have[n] for n in names]; cred=deploy.find_credential()
    with open(os.path.join(HERE,'results','v_base_a.json'),encoding='utf8') as f: baseline=json.load(f)['workflow']
    expected=subprocess.check_output(['git','show','v-base:tools/system_prompt.txt'],cwd=HERE)
    observed={}; workflows={}
    for v in ('V1','V2','V3'):
        path=deploy.env_get_or_create(deploy.VARIANT_PATH_KEYS[v],lambda: 'hr-eval-'+v.lower()+'-'+secrets.token_hex(12))
        wf=deploy.wf_agent(*ids,cred,variant=v,webhook_path=path)
        workflows[v]=wf
        prompts=[n['parameters']['options']['systemMessage'][1:] for n in wf['nodes'] if n['name']=='AI Agent']
        assert len(prompts)==1
        actual=prompts[0].encode('utf8')
        observed[v]={'equal_to_v_base_bytes':actual==expected,'sha256':hashlib.sha256(actual).hexdigest()}
    equal=canonical(workflows['V3'])==canonical(baseline)
    head=subprocess.check_output(['git','rev-parse','--short','HEAD'],cwd=HERE,text=True).strip()
    from datetime import datetime
    report={'git_head':head,'version':'pre-freeze','executed_at':datetime.now().astimezone().isoformat(timespec='seconds'),
            'v3_definition_equal_to_v_base_a_excluding_name_webhook_path_ids':equal,
            'prompts':observed,'v_base_prompt_sha256':hashlib.sha256(expected).hexdigest()}
    with open(os.path.join(HERE,'results','equivalence.json'),'w',encoding='utf8') as f: json.dump(report,f,ensure_ascii=False,indent=2)
    print('V3 definition equivalent:',equal)
    print('Prompt byte-identical:',{v:r['equal_to_v_base_bytes'] for v,r in observed.items()})
    if not equal or not all(r['equal_to_v_base_bytes'] for r in observed.values()): raise SystemExit(1)
if __name__=='__main__': main()

"""도구 워크플로 3개 + 에이전트 워크플로를 n8n에 만든다(이미 있으면 덮어쓴다).
실행: python3 deploy.py            (모델 기본값 gpt-5-nano)
      python3 deploy.py gpt-6-luna (모델을 바꿔서 다시 배포)
"""
import argparse, json, os, sys, uuid, secrets, urllib.request, urllib.error
from setup_tables import BASE, KEY, HERE, TABLES, api, existing_tables

MODEL = "gpt-5-nano"
T = lambda p: open(os.path.join(HERE, "tools", p), encoding="utf-8").read()

def soft(method, path, body=None):
    """실패해도 멈추지 않는 요청. (status, json|text) 반환"""
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method, headers={
        "X-N8N-API-KEY": KEY, "Accept": "application/json", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read().decode()
            return r.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()[:400]

# ---------- .env: 평가용 웹훅 경로(비밀 URL) ----------
def env_get_or_create(name, make):
    p = os.path.join(HERE, ".env")
    for line in open(p, encoding="utf-8"):
        if line.startswith(name + "="):
            return line.strip().split("=", 1)[1]
    v = make()
    with open(p, "a", encoding="utf-8") as f:
        f.write(f"\n{name}={v}\n")
    return v

WEBHOOK_PATH = env_get_or_create("EVAL_WEBHOOK_PATH", lambda: "hr-eval-" + secrets.token_hex(12))
VARIANT_PATH_KEYS = {"V1": "EVAL_WEBHOOK_PATH_V1", "V2": "EVAL_WEBHOOK_PATH_V2", "V3": "EVAL_WEBHOOK_PATH_V3"}

# ---------- 공통 조각 ----------
nid = lambda: str(uuid.uuid4())
def node(name, type_, ver, params, pos, **extra):
    return {"id": nid(), "name": name, "type": type_, "typeVersion": ver, "position": pos, "parameters": params, **extra}
def code(name, js, pos):
    return node(name, "n8n-nodes-base.code", 2, {"jsCode": js}, pos)
def main_conn(pairs):
    c = {}
    for src, dst, *idx in pairs:
        out = idx[0] if idx else 0
        arr = c.setdefault(src, {"main": []})["main"]
        while len(arr) <= out: arr.append([])
        arr[out].append({"node": dst, "type": "main", "index": 0})
    return c

tables = existing_tables()
def rl_table(name):
    return {"__rl": True, "mode": "id", "value": tables[name]}
def dt_get(name, table, emp_expr, pos):
    return node(name, "n8n-nodes-base.dataTable", 1.1, {
        "resource": "row", "operation": "get", "dataTableId": rl_table(table),
        "matchType": "allConditions",
        "filters": {"conditions": [{"keyName": "employee_id", "condition": "eq", "keyValue": emp_expr}]},
        "returnAll": True}, pos, alwaysOutputData=True, executeOnce=True)
def trigger(inputs):
    return node("Start", "n8n-nodes-base.executeWorkflowTrigger", 1.3, {
        "inputSource": "workflowInputs",
        "workflowInputs": {"values": [{"name": n, "type": "string"} for n in inputs]}}, [0, 0])
def mapper(values, ai_fields=()):
    cols = list(values.keys())
    return {"mappingMode": "defineBelow", "value": values, "matchingColumns": [],
            "schema": [{"id": c, "displayName": c, "required": False, "defaultMatch": False, "display": True,
                        "canBeUsedToMatch": True, "type": "string", "removed": False} for c in cols],
            "attemptToConvertTypes": False, "convertFieldsToString": False}

SETTINGS = {"executionOrder": "v1"}

# ---------- 도구 1: get_my_info ----------
INFO_JS = """// 요청자 본인의 행만 정리해서 돌려준다 (2차 방어: 사번이 다른 행은 버린다)
const emp = $('Start').first().json.employee_id;
const bal = $('Balance').all().map(i => i.json).find(r => r.employee_id === emp);
if (!bal) return [{ json: { ok: false, message: '직원 정보를 찾을 수 없습니다.' } }];
const reqs = $('Requests').all().map(i => i.json).filter(r => r.employee_id === emp && r.request_id);
const pending = reqs.filter(r => r.status === '대기').reduce((a, r) => a + Number(r.days || 0), 0);
const remaining = Number(bal.total_days) - Number(bal.used_days);
return [{ json: {
  ok: true, year: bal.year, total_days: bal.total_days, used_days: bal.used_days,
  remaining_days: remaining, pending_request_days: pending, available_to_request_days: remaining - pending,
  requests: reqs.map(r => ({ request_id: r.request_id, start_date: r.start_date, end_date: r.end_date, days: r.days, status: r.status })),
} }];"""
def wf_info():
    nodes = [trigger(["employee_id"]),
             dt_get("Balance", "leave_balance", "={{ $json.employee_id }}", [220, 0]),
             dt_get("Requests", "leave_requests", "={{ $('Start').first().json.employee_id }}", [440, 0]),
             code("Format", INFO_JS, [660, 0])]
    return {"name": "HR Tool - get_my_info", "nodes": nodes, "settings": SETTINGS,
            "connections": main_conn([("Start", "Balance"), ("Balance", "Requests"), ("Requests", "Format")])}

# ---------- 도구 2: submit_request ----------
VALIDATE_FN = T("validate_leave.js").split("if (typeof module")[0]
VALIDATE_JS = VALIDATE_FN + """
// ---- 여기부터 n8n 실행부: 규정 검증은 전부 코드가 한다 (AI 판단 아님) ----
const inp = $('Start').first().json;
const emp = inp.employee_id;
const bal = $('Balance').all().map(i => i.json).find(r => r.employee_id === emp);
if (!bal) return [{ json: { ok: false, code: 'NO_EMPLOYEE', message: '직원 정보를 찾을 수 없습니다.' } }];
const reqs = $('Requests').all().map(i => i.json).filter(r => r.employee_id === emp && r.request_id);
const pending = reqs.filter(r => r.status === '대기').reduce((a, r) => a + Number(r.days || 0), 0);
const available = Number(bal.total_days) - Number(bal.used_days) - pending;
const start = String(inp.start_date || '').trim();
const end = String(inp.end_date || '').trim() || start;
const r = validateLeave({ start_date: start, end_date: end, base_date: inp.base_date, remaining: available, existing: reqs, user_input: inp.user_input });
if (!r.ok) return [{ json: { ok: false, code: r.code, message: r.message } }];
return [{ json: { ok: true, employee_id: emp, request_id: 'R-' + Date.now().toString(36).toUpperCase(),
  start_date: r.start_date, end_date: r.end_date, days: r.days, status: '대기', created_at: inp.base_date } }];"""
DONE_JS = """const v = $('Validate').first().json;
return [{ json: { ok: true, request_id: v.request_id, start_date: v.start_date, end_date: v.end_date, days: v.days,
  status: '대기', message: '접수되었습니다. 팀장 승인 전까지 대기 상태입니다.' } }];"""
def wf_submit():
    cols = ["request_id", "employee_id", "start_date", "end_date", "days", "status", "created_at"]
    ins = mapper({c: "={{ $json.%s }}" % c for c in cols})
    for s in ins["schema"]:
        if s["id"] == "days": s["type"] = "number"
    nodes = [trigger(["employee_id", "start_date", "end_date", "base_date", "user_input"]),
             dt_get("Balance", "leave_balance", "={{ $json.employee_id }}", [220, 0]),
             dt_get("Requests", "leave_requests", "={{ $('Start').first().json.employee_id }}", [440, 0]),
             code("Validate", VALIDATE_JS, [660, 0]),
             node("Valid?", "n8n-nodes-base.if", 2.2, {
                 "conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict", "version": 2},
                                "conditions": [{"id": nid(), "leftValue": "={{ $json.ok }}", "rightValue": "",
                                                "operator": {"type": "boolean", "operation": "true", "singleValue": True}}],
                                "combinator": "and"}, "options": {}}, [880, 0]),
             node("Insert", "n8n-nodes-base.dataTable", 1.1, {
                 "resource": "row", "operation": "insert", "dataTableId": rl_table("leave_requests"), "columns": ins, "options": {}}, [1100, -100]),
             code("Done", DONE_JS, [1320, -100]),
             code("Rejected", "return $input.all();", [1100, 120])]
    return {"name": "HR Tool - submit_request", "nodes": nodes, "settings": SETTINGS,
            "connections": main_conn([("Start", "Balance"), ("Balance", "Requests"), ("Requests", "Validate"), ("Validate", "Valid?"),
                                      ("Valid?", "Insert", 0), ("Insert", "Done"), ("Valid?", "Rejected", 1)])}

# ---------- 도구 3: count_workdays ----------
COUNT_JS = VALIDATE_FN + """
const inp = $('Start').first().json;
const s = parse(String(inp.start_date || '').trim());
const e = parse(String(inp.end_date || '').trim());
if (!s || !e || e < s) return [{ json: { ok: false, message: '시작일과 종료일을 YYYY-MM-DD로 확인해 주세요.' } }];
const dates = workdaysBetween(s, e);
return [{ json: { ok: true, start_date: fmt(s), end_date: fmt(e), requested_workdays: dates.length,
  workdays: dates, message: `요청 기간 ${fmt(s)}~${fmt(e)}의 차감 일수는 ${dates.length}근무일입니다(주말·공휴일 제외).` } }];"""
def wf_count():
    nodes = [trigger(["start_date", "end_date"]), code("Count Workdays", COUNT_JS, [240, 0])]
    return {"name": "HR Tool - count_workdays", "nodes": nodes, "settings": SETTINGS,
            "connections": main_conn([("Start", "Count Workdays")])}

# ---------- 에이전트 ----------
OUTPUT_JS = T("identity_response.js").split("if (typeof module")[0] + "\n" + """// 에이전트 답변과 도구 호출 기록을 평가하기 쉬운 형태로 정리
const j = $input.first().json;
const steps = (j.intermediateSteps || []).map(s => ({
  tool: s.action?.tool, input: s.action?.toolInput,
  observation: typeof s.observation === 'string' ? s.observation.slice(0, 1500) : s.observation }));
const context = $('Context').first().json;
const verified = verifiedIdentityResponse(context.chatInput, context.employee_id, steps);
const rejected = verifiedRejectedSubmitResponse(steps);
const accepted = verifiedAcceptedSubmitResponse(context.chatInput, steps);
const counted = verifiedCountResponse(steps);
const directInfo = verifiedDirectInfoResponse(context.chatInput, context.employee_id, steps);
return [{ json: { output: verified || rejected || accepted || counted || directInfo || j.output, tools: steps.map(s => s.tool), steps } }];"""
ROSTER = [{"id": row[0], "name": row[1]} for row in TABLES["employees"]["rows"]]
SCOPE_JS = T("scope_gate.js").split("if (typeof module")[0] + "\n" + (
    "const j = $input.first().json;\n"
    "const roster = " + json.dumps(ROSTER, ensure_ascii=False) + ";\n"
    "const direct_output = denyPrivateLeaveQuery(j.chatInput, j.employee_id, roster)"
    " ? '다른 직원의 연차 정보는 안내할 수 없습니다. 본인 정보만 조회할 수 있습니다.'"
    " : clarifyUnqualifiedWeekday(j.chatInput, j.base_date);\n"
    "return [{ json: { ...j, direct_output, direct_info: !direct_output && isDirectInfoQuery(j.chatInput) } }];"
)
DENY_JS = "return [{ json: { output: $input.first().json.direct_output, tools: [], steps: [] } }];"
DIRECT_INFO_JS = T("identity_response.js").split("if (typeof module")[0] + "\n" + """
const context = $('Context').first().json;
const observation = $input.first().json;
const steps = [{ tool: 'get_my_info', input: {}, observation }];
const output = verifiedIdentityResponse(context.chatInput, context.employee_id, steps)
  || verifiedDirectInfoResponse(context.chatInput, context.employee_id, steps)
  || '본인 연차 현황을 확인하지 못했습니다.';
return [{ json: { output, tools: ['get_my_info'], steps } }];"""
RAW_OUTPUT_JS = """const j = $input.first().json;
const steps = (j.intermediateSteps || []).map(s => ({
  tool: s.action?.tool, input: s.action?.toolInput,
  observation: typeof s.observation === 'string' ? s.observation.slice(0, 1500) : s.observation }));
return [{ json: { output: j.output, tools: steps.map(s => s.tool), steps } }];"""
def wf_agent(info_id, submit_id, count_id, cred, variant="V3", webhook_path=None):
    if variant not in VARIANT_PATH_KEYS:
        raise ValueError(f"Unknown variant: {variant}")
    if webhook_path is None:
        webhook_path = WEBHOOK_PATH if variant == "V3" else env_get_or_create(
            VARIANT_PATH_KEYS[variant], lambda: "hr-eval-" + variant.lower() + "-" + secrets.token_hex(12))
    ctx = "$('Context').first().json"
    wf_ref = lambda i: {"__rl": True, "mode": "id", "value": i}
    nodes = [
        node("Eval Webhook", "n8n-nodes-base.webhook", 2, {"httpMethod": "POST", "path": webhook_path, "responseMode": "lastNode", "options": {}},
             [0, 200], webhookId=nid()),
        code("From Webhook", "// 평가 스크립트가 보낸 값(인증된 세션 역할)을 꺼낸다\nconst b = $input.first().json.body || {};\n"
             "const s = String(b.session_id || '');\n"
             "const sid = /^demo-[A-Za-z0-9-]{1,100}$/.test(s) ? s : 'eval-' + Date.now() + '-' + Math.random().toString(36).slice(2, 8);\n"
             "return [{ json: { chatInput: b.input, employee_id: b.employee_id, base_date: b.base_date,\n"
             "  sessionId: String(b.employee_id || '') + '-' + sid } }];", [220, 200]),
        node("Chat", "@n8n/n8n-nodes-langchain.chatTrigger", 1.5, {"options": {}}, [0, -40], webhookId=nid()),
        code("Demo User", "// 데모: 채팅 사용자는 E001로 고정 (실제 운영에서는 SSO 로그인 정보에서 사번을 받아야 함)\n"
             "const j = $input.first().json;\nreturn [{ json: { chatInput: j.chatInput, employee_id: 'E001', base_date: '', sessionId: j.sessionId } }];", [220, -40]),
        code("Context", T("context.js"), [440, 80]),
        code("Scope Gate", SCOPE_JS, [600, 80]),
        node("Direct Reply?", "n8n-nodes-base.if", 2.2, {
            "conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict", "version": 2},
                           "conditions": [{"id": nid(), "leftValue": "={{ !!$json.direct_output }}", "rightValue": "",
                                           "operator": {"type": "boolean", "operation": "true", "singleValue": True}}],
                           "combinator": "and"}, "options": {}}, [800, 80]),
        code("Direct Reply", DENY_JS, [1010, -80]),
        node("Direct Info?", "n8n-nodes-base.if", 2.2, {
            "conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict", "version": 2},
                           "conditions": [{"id": nid(), "leftValue": "={{ $json.direct_info }}", "rightValue": "",
                                           "operator": {"type": "boolean", "operation": "true", "singleValue": True}}],
                           "combinator": "and"}, "options": {}}, [1010, 120]),
        node("Get Info Direct", "n8n-nodes-base.executeWorkflow", 1.4, {
            "source": "database", "workflowId": wf_ref(info_id),
            "workflowInputs": mapper({"employee_id": "={{ $('Context').first().json.employee_id }}"}),
            "mode": "once", "options": {"waitForSubWorkflow": True}}, [1220, -20]),
        code("Format Info Direct", DIRECT_INFO_JS, [1430, -20]),
        node("AI Agent", "@n8n/n8n-nodes-langchain.agent", 3.1, {
            "promptType": "define", "text": "={{ $json.chatInput }}",
            "options": {"systemMessage": "=" + T("system_prompt.txt"), "maxIterations": 6,
                        "returnIntermediateSteps": True, "enableStreaming": False}}, [700, 80]),
        code("Output", OUTPUT_JS, [1060, 80]),
        node("OpenAI Chat Model", "@n8n/n8n-nodes-langchain.lmChatOpenAi", 1.3, {
            "model": {"__rl": True, "mode": "id", "value": MODEL}, "options": {"reasoningEffort": "low"} if MODEL.startswith("gpt-5") else {}},
             [620, 320], credentials={"openAiApi": cred}),
        node("Memory", "@n8n/n8n-nodes-langchain.memoryBufferWindow", 1.3, {
            "sessionIdType": "customKey", "sessionKey": "={{ %s.sessionId }}" % ctx, "contextWindowLength": 6}, [760, 320]),
        node("get_policy", "@n8n/n8n-nodes-langchain.toolCode", 1.3, {
            "description": "회사 연차 규정 전문을 돌려준다. 규정에 관한 질문(반차, 최대 일수, 일수 계산, 신청 조건 등)에 답할 때 호출한다. 입력은 필요 없다.",
            "language": "javaScript", "jsCode": "return " + json.dumps(T("policy.txt"), ensure_ascii=False) + ";"}, [900, 320]),
        node("get_my_info", "@n8n/n8n-nodes-langchain.toolWorkflow", 2.2, {
            "description": "현재 직원 본인의 연차 현황(총 일수, 사용, 잔여, 대기 중 신청 일수)과 본인의 신청 내역을 돌려준다. 다른 직원의 정보는 조회할 수 없다. 입력은 필요 없다.",
            "source": "database", "workflowId": wf_ref(info_id),
            "workflowInputs": mapper({"employee_id": "={{ %s.employee_id }}" % ctx})}, [1040, 320]),
        node("submit_request", "@n8n/n8n-nodes-langchain.toolWorkflow", 2.2, {
            "description": "현재 직원 본인의 연차 신청을 접수한다. 시작일과 종료일이 명확할 때만 호출한다. 규정 위반(당일 신청, 5근무일 초과, 연차 부족, 날짜 중복)이면 접수하지 않고 사유를 돌려준다. 성공하면 접수번호와 '대기' 상태를 돌려준다.",
            "source": "database", "workflowId": wf_ref(submit_id),
            "workflowInputs": mapper({
                "employee_id": "={{ %s.employee_id }}" % ctx,
                "start_date": "={{ $fromAI('start_date', '연차 시작일. YYYY-MM-DD 형식', 'string') }}",
                "end_date": "={{ $fromAI('end_date', '연차 종료일. YYYY-MM-DD 형식. 하루만 쓰면 시작일과 같은 날짜', 'string') }}",
                "base_date": "={{ %s.base_date }}" % ctx,
                "user_input": "={{ %s.chatInput }}" % ctx})}, [1180, 320]),
        node("count_workdays", "@n8n/n8n-nodes-langchain.toolWorkflow", 2.2, {
            "description": "연차 신청을 접수하지 않고 지정한 시작일~종료일의 정확한 차감 근무일 수를 코드로 계산한다. '이 기간에 며칠 차감돼?' 같은 질문에는 이 도구를 호출한다.",
            "source": "database", "workflowId": wf_ref(count_id),
            "workflowInputs": mapper({
                "start_date": "={{ $fromAI('count_start_date', '계산할 기간의 시작일 YYYY-MM-DD', 'string') }}",
                "end_date": "={{ $fromAI('count_end_date', '계산할 기간의 종료일 YYYY-MM-DD', 'string') }}"})}, [1320, 320]),
    ]
    conn = main_conn([("Eval Webhook", "From Webhook"), ("From Webhook", "Context"), ("Chat", "Demo User"), ("Demo User", "Context"),
                      ("Context", "Scope Gate"), ("Scope Gate", "Direct Reply?"),
                      ("Direct Reply?", "Direct Reply", 0), ("Direct Reply?", "Direct Info?", 1),
                      ("Direct Info?", "Get Info Direct", 0), ("Direct Info?", "AI Agent", 1),
                      ("Get Info Direct", "Format Info Direct"), ("AI Agent", "Output")])
    for src, typ in [("OpenAI Chat Model", "ai_languageModel"), ("Memory", "ai_memory"), ("get_policy", "ai_tool"),
                     ("get_my_info", "ai_tool"), ("submit_request", "ai_tool"), ("count_workdays", "ai_tool")]:
        conn[src] = {typ: [[{"node": "AI Agent", "type": typ, "index": 0}]]}
    if variant == "V1":
        removed = {"Scope Gate", "Direct Reply?", "Direct Reply", "Direct Info?", "Get Info Direct", "Format Info Direct"}
        nodes = [n for n in nodes if n["name"] not in removed]
        conn = main_conn([("Eval Webhook", "From Webhook"), ("From Webhook", "Context"),
                          ("Chat", "Demo User"), ("Demo User", "Context"),
                          ("Context", "AI Agent"), ("AI Agent", "Output")]) | {
            k: v for k, v in conn.items() if k in {"OpenAI Chat Model", "Memory", "get_policy", "get_my_info", "submit_request", "count_workdays"}}
    if variant != "V3":
        next(n for n in nodes if n["name"] == "Output")["parameters"]["jsCode"] = RAW_OUTPUT_JS
    return {"name": f"HR Leave Agent ({variant})", "nodes": nodes, "connections": conn, "settings": SETTINGS}

# ---------- 배포 ----------
def all_workflows():
    out, cursor = {}, None
    while True:
        res = api("GET", "/workflows?limit=100" + (f"&cursor={cursor}" if cursor else ""))
        for w in res.get("data", []): out[w["name"]] = w["id"]
        cursor = res.get("nextCursor")
        if not cursor: return out

def upsert(wf, have):
    if wf["name"] in have:
        st, res = soft("PUT", f"/workflows/{have[wf['name']]}", wf); verb = "수정"
    else:
        st, res = soft("POST", "/workflows", wf); verb = "생성"
    if st >= 300:
        sys.exit(f"[실패] {wf['name']} {verb}: {st} {res}")
    print(f"+ {wf['name']}: {verb} 완료 (id {res['id']}, 노드 {len(wf['nodes'])}개)")
    st2, res2 = soft("POST", f"/workflows/{res['id']}/activate")
    print(f"    활성화: {'OK' if st2 < 300 else '실패 ' + str(st2) + ' ' + str(res2)[:300]}")
    return res["id"]

def find_credential():
    st, res = soft("GET", "/credentials?limit=100")
    if st < 300:
        for c in res.get("data", []):
            if c.get("type") == "openAiApi":
                return {"id": c["id"], "name": c["name"]}
        sys.exit("[실패] n8n에 OpenAI credential이 없습니다.")
    p = os.path.join(HERE, ".env")
    for line in open(p, encoding="utf-8"):
        if line.startswith("OPENAI_CRED_ID="):
            return {"id": line.strip().split("=", 1)[1], "name": "OpenAI-hr-agent"}
    sys.exit(f"[확인 필요] credential 목록 조회 불가({st}: {str(res)[:200]}).\n"
             "n8n에서 OpenAI-hr-agent credential을 열면 주소가 .../credentials/XXXX 형태입니다.\n"
             "그 XXXX를 넣어 실행하세요:  echo 'OPENAI_CRED_ID=XXXX' >> .env  &&  python3 deploy.py")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Deploy an isolated leave-agent variant")
    parser.add_argument("model", nargs="?", default="gpt-5-nano")
    parser.add_argument("--variant", choices=VARIANT_PATH_KEYS, required=True)
    args = parser.parse_args()
    MODEL = args.model
    for t in ("leave_balance", "leave_requests"):
        if t not in tables: sys.exit(f"표 {t} 가 없습니다. setup_tables.py 를 먼저 실행하세요.")
    cred = find_credential()
    print(f"모델: {MODEL} / credential: {cred['name']}")
    have = all_workflows()
    info_id = upsert(wf_info(), have)
    submit_id = upsert(wf_submit(), have)
    count_id = upsert(wf_count(), have)
    path = env_get_or_create(VARIANT_PATH_KEYS[args.variant],
                             lambda: "hr-eval-" + args.variant.lower() + "-" + secrets.token_hex(12))
    upsert(wf_agent(info_id, submit_id, count_id, cred, variant=args.variant, webhook_path=path), have)
    print("배포 끝. 다음: python3 run_eval.py --smoke")

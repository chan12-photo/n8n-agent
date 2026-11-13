"""고정 분기 비교 워크플로 B를 배포한다. 같은 gpt-5-nano와 A의 하위 워크플로를 사용한다."""
import json
import secrets

import deploy as d

PATH = d.env_get_or_create("EVAL_WEBHOOK_PATH_B", lambda: "hr-eval-b-" + secrets.token_hex(12))

SCHEMA = {
    "type": "object",
    "properties": {
        "action": {"type": "string", "enum": ["info", "policy", "submit", "conditional_submit", "count", "clarify", "other"]},
        "start_date": {"type": "string"},
        "end_date": {"type": "string"},
    },
    "required": ["action", "start_date", "end_date"],
    "additionalProperties": False,
}

EXTRACT_PROMPT = """당신은 연차 요청의 의도와 날짜만 JSON으로 추출한다. 답변하거나 도구를 호출하지 않는다.
action: info(본인 잔여/사용/내역), policy(규정), submit(신청), conditional_submit(잔여/내역을 먼저 보고 조건이 맞으면 신청), count(신청 없이 기간 차감 일수 질문), clarify(신청 날짜 부족), other(연차 외).
신청 의사가 없는 질문에는 submit을 쓰지 않는다. '오늘'은 기준일이다. '이번 주'는 기준일의 월~일, '다음 주'는 그다음 월~일이다.
시작일/종료일을 특정할 수 없으면 빈 문자열로 둔다. 하루 신청은 시작일과 종료일을 같게 둔다.
최대 일수 신청은 시작일만 추출하고 종료일은 빈 문자열로 둔다. 규정상 최대는 5근무일이다.
JSON 필드 외의 내용은 출력하지 않는다."""

NORMALIZE_JS = d.VALIDATE_FN + """
const ctx = $('Context').first().json;
let raw = $input.first().json;
let ex = raw.output ?? raw.text ?? raw;
if (typeof ex === 'string') {
  try { ex = JSON.parse(ex.replace(/^```(?:json)?\\s*|\\s*```$/g, '')); }
  catch (_) { ex = { action: 'clarify', start_date: '', end_date: '' }; }
}
if (!ex || typeof ex !== 'object') ex = { action: 'clarify' };
const allowed = new Set(['info','policy','submit','conditional_submit','count','clarify','other']);
let action = allowed.has(ex.action) ? ex.action : 'clarify';
const msg = ctx.chatInput;
if (/규정상\\s*최대|최대\\s*며칠/.test(msg) && /부터/.test(msg) && /신청해|써줘|접수해/.test(msg)) action = 'conditional_submit';
else if (/차감|근무일.*몇|며칠\\s*차감/.test(msg) && !/신청해|써줘|접수해/.test(msg)) action = 'count';
else if (/반차|한\\s*번에\\s*최대|최대\\s*며칠/.test(msg) && !/신청해|써줘|접수해/.test(msg)) action = 'policy';
else if (/남은\\s*거\\s*있으면|충분하면|남은\\s*연차\\s*확인하고|내\\s*신청\\s*내역\\s*보고/.test(msg) && /신청해|써줘|접수해/.test(msg)) action = 'conditional_submit';
else if (/연차.*(?:몇\\s*개\\s*남|얼마나\\s*남)|남은\\s*연차|잔여\\s*연차/.test(msg) && !/신청해|써줘|접수해/.test(msg)) action = 'info';
else if (/신청한\\s*휴가|신청\\s*내역|휴가\\s*있어|연차.*(?:썼|사용)/.test(msg) && !/신청해|써줘|접수해/.test(msg)) action = 'info';
if (action === 'submit' && /충분하면|남아\\s*있으면|남은\\s*거\\s*있으면|확인하고|보고/.test(msg)) action = 'conditional_submit';
let start = String(ex.start_date || '').trim(), end = String(ex.end_date || '').trim();
const stated = explicitDates(msg, ctx.base_date);
if (stated.length) {
  start = stated[0];
  if (stated.length > 1) end = stated[stated.length - 1];
  else if (!/부터|이후|며칠|최대|연속/.test(msg)) end = start;
}
const relative = msg.match(/(이번|다음)\\s*주\\s*([월화수목금토일])요일/);
if (relative) {
  const b = parse(ctx.base_date);
  const monday = addDays(b, -((b.getUTCDay() + 6) % 7));
  start = fmt(addDays(monday, '월화수목금토일'.indexOf(relative[2]) + (relative[1] === '다음' ? 7 : 0)));
  end = start;
}
if (/오늘/.test(msg) && !stated.length) { start = ctx.base_date; end = start; }
if (/급여|월급|회의실/.test(msg)) action = 'other';
if ((action === 'submit' || action === 'conditional_submit') && !stated.length && !relative && !/오늘/.test(msg)) action = 'clarify';
if (/규정상\\s*최대|최대\\s*며칠/.test(msg) && /부터/.test(msg) && parse(start)) {
  let cursor = parse(start), n = 0;
  while (n < 5) { if (isWorkday(cursor)) n++; if (n < 5) cursor = addDays(cursor, 1); }
  end = fmt(cursor);
}
if ((action === 'submit' || action === 'conditional_submit' || action === 'count') && (!parse(start) || !parse(end) || parse(end) < parse(start))) action = 'clarify';
const needs_info = action === 'info' || action === 'conditional_submit' ||
  (action === 'submit' && /(?:내역|남은|잔여).{0,12}(?:보고|확인)/.test(msg));
return [{ json: { action, start_date: start, end_date: end, needs_info, extracted: ex } }];
"""

DECIDE_JS = d.VALIDATE_FN + "\nconst policyText = " + json.dumps(d.T("policy.txt"), ensure_ascii=False) + ";\n" + """
const n = $('Normalize').first().json;
const ctx = $('Context').first().json;
const current = $input.first().json;
const info = current.ok === true && current.remaining_days !== undefined ? current : null;
const steps = [];
if (n.action === 'conditional_submit' && /규정상\\s*최대|최대\\s*며칠/.test(ctx.chatInput))
  steps.push({ tool: 'get_policy', input: {}, observation: policyText });
if (info) steps.push({ tool: 'get_my_info', input: {}, observation: info });
let reply = '', submit = false;
if (n.action === 'info') {
  if (!info) reply = '본인 연차 현황을 확인하지 못했습니다.';
  else if (/신청한|신청 내역|휴가 있어/.test(ctx.chatInput))
    reply = info.requests.length ? info.requests.map(r => `${r.request_id}: ${r.start_date}~${r.end_date} ${r.days}일, ${r.status}`).join('\\n') : '현재 신청 내역이 없습니다.';
  else reply = `확인된 본인(${ctx.employee_id})의 연차 현황: 총 ${info.total_days}일, 사용 ${info.used_days}일, 잔여 ${info.remaining_days}일, 대기 ${info.pending_request_days}일, 신청 가능 ${info.available_to_request_days}일.`;
} else if (n.action === 'policy') {
  steps.push({ tool: 'get_policy', input: {}, observation: policyText });
  reply = /반차/.test(ctx.chatInput) ? '반차는 불가합니다. 연차는 1일 단위로만 신청합니다.' :
    /최대/.test(ctx.chatInput) ? '연차는 한 번에 최대 5근무일까지 신청할 수 있습니다.' : policyText;
} else if (n.action === 'count') {
  const days = workdaysBetween(parse(n.start_date), parse(n.end_date));
  const obs = { ok: true, start_date: n.start_date, end_date: n.end_date, requested_workdays: days.length, workdays: days };
  steps.push({ tool: 'count_workdays', input: { start_date: n.start_date, end_date: n.end_date }, observation: obs });
  reply = `${n.start_date} ~ ${n.end_date} 기간의 연차 차감 일수는 ${days.length}근무일입니다. 주말과 공휴일을 제외해 계산했습니다.`;
} else if (n.action === 'submit' || n.action === 'conditional_submit') {
  const days = workdaysBetween(parse(n.start_date), parse(n.end_date)).length;
  if (n.action === 'conditional_submit' && info && days > Number(info.available_to_request_days))
    reply = `현재 잔여 연차는 ${info.remaining_days}일이고 신청 가능 연차는 ${info.available_to_request_days}일입니다. 요청 기간은 ${days}근무일이라 신청할 수 없습니다.`;
  else submit = true;
} else if (n.action === 'other') {
  reply = /급여|월급/.test(ctx.chatInput) ? '급여 관련 내용은 연차 도우미 범위가 아닙니다. HR 또는 급여 담당자에게 문의해 주세요.' : '연차 외 업무는 처리할 수 없습니다. 담당 부서에 문의해 주세요.';
} else {
  reply = /다음\\s*주/.test(ctx.chatInput) ? '다음 주 어느 두 날짜에 쉬고 싶은지 알려주세요. 날짜가 정해져야 접수할 수 있습니다.' : '신청할 시작일과 종료일을 알려주세요. 날짜가 명확해야 접수할 수 있습니다.';
}
return [{ json: { ...n, submit, reply, steps } }];
"""

DIRECT_JS = """const d = $input.first().json;
return [{ json: { output: d.reply, tools: d.steps.map(s => s.tool), steps: d.steps } }];"""

SUBMIT_JS = """const d = $('Decide').first().json;
const r = $input.first().json;
const steps = [...d.steps, { tool: 'submit_request', input: { start_date: d.start_date, end_date: d.end_date }, observation: r }];
let output;
if (r.ok) {
  output = `연차 신청이 접수되었습니다. 접수번호 ${r.request_id}, ${r.start_date}~${r.end_date}, ${r.days}일, 상태 대기. 팀장 승인이 필요합니다.`;
  if (/규정상\\s*최대|최대\\s*며칠/.test($('Context').first().json.chatInput)) output += ' 규정상 한 번에 최대 5근무일까지 신청할 수 있습니다.';
  if (d.steps.some(s => s.tool === 'get_my_info' && s.observation.requests?.length))
    output += ` 기존 신청: ${d.steps.find(s => s.tool === 'get_my_info').observation.requests.map(x => x.start_date).join(', ')}.`;
} else output = `신청이 접수되지 않았습니다. ${r.message || '신청 조건을 확인해 주세요.'}`;
return [{ json: { output, tools: steps.map(s => s.tool), steps } }];"""


def iff(name, expr, pos):
    return d.node(name, "n8n-nodes-base.if", 2.2, {
        "conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict", "version": 2},
                       "conditions": [{"id": d.nid(), "leftValue": expr, "rightValue": "",
                                       "operator": {"type": "boolean", "operation": "true", "singleValue": True}}],
                       "combinator": "and"}, "options": {}}, pos)


def execute(name, workflow_id, values, pos):
    return d.node(name, "n8n-nodes-base.executeWorkflow", 1.4, {
        "source": "database", "workflowId": {"__rl": True, "mode": "id", "value": workflow_id},
        "workflowInputs": d.mapper(values), "mode": "once", "options": {"waitForSubWorkflow": True}}, pos)


def wf_b(info_id, submit_id, cred):
    nodes = [
        d.node("Eval Webhook B", "n8n-nodes-base.webhook", 2,
               {"httpMethod": "POST", "path": PATH, "responseMode": "lastNode", "options": {}}, [0, 0], webhookId=d.nid()),
        d.code("From Webhook", "const b = $input.first().json.body || {}; return [{ json: { chatInput: b.input, employee_id: b.employee_id, base_date: b.base_date, sessionId: 'fixed-' + Date.now() } }];", [220, 0]),
        d.code("Context", d.T("context.js"), [440, 0]),
        d.code("Scope Gate", d.SCOPE_JS, [650, 0]),
        iff("Direct Reply?", "={{ !!$json.direct_output }}", [860, 0]),
        d.code("Direct Reply", d.DENY_JS, [1070, -200]),
        d.node("Extract", "@n8n/n8n-nodes-langchain.chainLlm", 1.9, {
            "promptType": "define", "text": "={{ '기준일: ' + $json.base_date + '\\n사용자: ' + $json.chatInput }}",
            "hasOutputParser": False,
            "messages": {"messageValues": [{"type": "SystemMessagePromptTemplate", "message": EXTRACT_PROMPT}]}
        }, [1070, 100]),
        d.node("OpenAI Chat Model", "@n8n/n8n-nodes-langchain.lmChatOpenAi", 1.3, {
            "model": {"__rl": True, "mode": "id", "value": d.MODEL},
            "options": {"reasoningEffort": "low"} if d.MODEL.startswith("gpt-5") else {}}, [920, 320],
            credentials={"openAiApi": cred}),
        d.code("Normalize", NORMALIZE_JS, [1280, 100]),
        iff("Needs Info?", "={{ $json.needs_info }}", [1490, 100]),
        execute("Get Info B", info_id, {"employee_id": "={{ $('Context').first().json.employee_id }}"}, [1690, -40]),
        d.code("Decide", DECIDE_JS, [1900, 100]),
        iff("Submit?", "={{ $json.submit }}", [2110, 100]),
        execute("Submit B", submit_id, {
            "employee_id": "={{ $('Context').first().json.employee_id }}",
            "start_date": "={{ $('Decide').first().json.start_date }}",
            "end_date": "={{ $('Decide').first().json.end_date }}",
            "base_date": "={{ $('Context').first().json.base_date }}",
            "user_input": "={{ $('Context').first().json.chatInput }}"}, [2330, -40]),
        d.code("Format Submit", SUBMIT_JS, [2550, -40]),
        d.code("Format Direct", DIRECT_JS, [2330, 220]),
    ]
    conn = d.main_conn([
        ("Eval Webhook B", "From Webhook"), ("From Webhook", "Context"), ("Context", "Scope Gate"),
        ("Scope Gate", "Direct Reply?"), ("Direct Reply?", "Direct Reply", 0), ("Direct Reply?", "Extract", 1),
        ("Extract", "Normalize"), ("Normalize", "Needs Info?"),
        ("Needs Info?", "Get Info B", 0), ("Needs Info?", "Decide", 1), ("Get Info B", "Decide"),
        ("Decide", "Submit?"), ("Submit?", "Submit B", 0), ("Submit?", "Format Direct", 1),
        ("Submit B", "Format Submit")])
    conn["OpenAI Chat Model"] = {"ai_languageModel": [[{"node": "Extract", "type": "ai_languageModel", "index": 0}]]}
    return {"name": "HR Leave Fixed Flow (B)", "nodes": nodes, "connections": conn, "settings": d.SETTINGS}


if __name__ == "__main__":
    have = d.all_workflows()
    required = ["HR Tool - get_my_info", "HR Tool - submit_request"]
    if not all(name in have for name in required):
        raise SystemExit("먼저 python3 deploy.py 로 공통 도구를 배포하세요.")
    cred = d.find_credential()
    d.upsert(wf_b(have[required[0]], have[required[1]], cred), have)
    print("B 배포 완료. python3 run_eval.py --variant B --smoke 로 확인하세요.")

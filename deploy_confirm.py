"""Deploy V4: V3 plus a user confirmation step right before a leave request is recorded.
Usage: python3 deploy_confirm.py   (run setup_tables.py and deploy.py --variant V3 first)
V1-V3, B and the shared submit_request sub-workflow stay exactly as frozen.
"""
import secrets
import sys

import deploy as d

CONFIRM_FN = d.T("confirm_request.js").split("if (typeof module")[0]
RESPONSE_FN = d.T("identity_response.js").split("if (typeof module")[0]

# ---------- Tool the AI sees as submit_request: validates only, never writes ----------
PREVIEW_JS = """const v = $input.first().json;
if (!v.ok) return [{ json: v }];
return [{ json: { ok: true, needs_confirmation: true, start_date: v.start_date, end_date: v.end_date, days: v.days,
  message: '아직 접수되지 않았습니다. 사용자가 확인해야 접수됩니다.' } }];"""


def wf_check():
    keep = ["Start", "Balance", "Requests", "Validate"]
    nodes = [n for n in d.wf_submit()["nodes"] if n["name"] in keep] + [d.code("Preview", PREVIEW_JS, [880, 0])]
    return {"name": "HR Tool - check_request", "nodes": nodes, "settings": d.SETTINGS,
            "connections": d.main_conn(list(zip(keep, keep[1:] + ["Preview"])))}


# ---------- V4 agent workflow ----------
REPLY_CHECK_JS = CONFIRM_FN + """
const ctx = $('Context').first().json;
const rows = $('Confirmations').all().map(i => i.json);
const pending = activePending(rows, ctx);
return [{ json: { pending, reply: pending ? classifyReply(ctx.chatInput) : null, next_seq: nextSeq(rows, ctx) } }];"""
CLOSE_ROW_JS = """const { pending, next_seq } = $('Reply Check').first().json;
return [{ json: { ...pending, state: 'closed', seq: next_seq } }];"""
CONFIRMED_JS = CONFIRM_FN + RESPONSE_FN + """
const { pending } = $('Reply Check').first().json;
const steps = [{ tool: 'submit_request', input: { start_date: pending.start_date, end_date: pending.end_date }, observation: $input.first().json }];
const output = verifiedAcceptedSubmitResponse('', steps) || verifiedRejectedSubmitResponse(steps)
  || '접수 결과를 확인하지 못했습니다. 신청 내역을 확인해 주세요.';
return [{ json: { output, tools: ['submit_request'], steps } }];"""
CANCELLED_JS = CONFIRM_FN + """
const { pending } = $('Reply Check').first().json;
return [{ json: { output: cancelledReply(pending), tools: [], steps: [] } }];"""
# Every answer passes here, so a proposal is always turned into a question and a dropped one is always reported.
CONFIRM_GATE_JS = CONFIRM_FN + """
const { output, tools, steps } = $input.first().json;
const ctx = $('Context').first().json;
const check = $('Reply Check').first().json;
const request = preparedRequest(steps);
const ready = !!request && !request.conflict;
let text = output;
if (ready) text = confirmationPrompt(request, steps);
else if (request) text = '한 번에 하나만 신청할 수 있습니다. 신청할 기간을 하나만 알려주세요. 아직 접수된 신청은 없습니다.';
if (check.pending) text += '\\n\\n' + droppedNotice(check.pending);
const row = ready ? { employee_id: ctx.employee_id, session_id: ctx.sessionId, state: 'waiting', ...request,
  base_date: ctx.base_date, user_input: ctx.chatInput, seq: check.next_seq + 1 } : null;
return [{ json: { reply: { output: text, tools, steps }, ready, row } }];"""

ROW = ["employee_id", "session_id", "state", "start_date", "end_date", "days", "base_date", "user_input", "seq"]


def insert_confirmation(name, pos):
    columns = d.mapper({c: "={{ $json.%s }}" % c for c in ROW})
    for s in columns["schema"]:
        if s["id"] in ("days", "seq"):
            s["type"] = "number"
    return d.node(name, "n8n-nodes-base.dataTable", 1.1, {
        "resource": "row", "operation": "insert", "dataTableId": d.rl_table("leave_confirmations"),
        "columns": columns, "options": {}}, pos)


def iff(name, expr, pos):
    return d.node(name, "n8n-nodes-base.if", 2.2, {
        "conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict", "version": 2},
                       "conditions": [{"id": d.nid(), "leftValue": expr, "rightValue": "",
                                       "operator": {"type": "boolean", "operation": "true", "singleValue": True}}],
                       "combinator": "and"}, "options": {}}, pos)


def wf_v4(info_id, submit_id, check_id, count_id, cred, webhook_path="offline"):
    wf = d.wf_agent(info_id, check_id, count_id, cred, variant="V3", webhook_path=webhook_path)
    tool = next(n for n in wf["nodes"] if n["name"] == "submit_request")
    tool["parameters"]["description"] = (
        "현재 직원 본인의 연차 신청 내용을 검사한다. 시작일과 종료일이 명확할 때만 호출한다. 이 도구는 접수하지 않는다. "
        "규정 위반이면 사유를 돌려주고, 문제가 없으면 시스템이 사용자에게 확인을 받은 뒤 접수한다.")
    check = "$('Reply Check').first().json"
    wf["name"] = "HR Leave Agent (V4)"
    wf["nodes"] += [
        d.dt_get("Confirmations", "leave_confirmations", "={{ $json.employee_id }}", [440, -400]),
        d.code("Reply Check", REPLY_CHECK_JS, [660, -400]),
        iff("Waiting?", "={{ !!$json.pending }}", [880, -400]),
        # Closed before submitting, so a failed or repeated run cannot reuse the same consent.
        d.code("Closed Row", CLOSE_ROW_JS, [1100, -500]),
        insert_confirmation("Close Confirmation", [1320, -500]),
        iff("Confirmed?", "={{ %s.reply === 'confirm' }}" % check, [1540, -500]),
        d.node("Submit Confirmed", "n8n-nodes-base.executeWorkflow", 1.4, {
            "source": "database", "workflowId": {"__rl": True, "mode": "id", "value": submit_id},
            "workflowInputs": d.mapper({c: "={{ %s.pending.%s }}" % (check, c)
                                        for c in ("employee_id", "start_date", "end_date", "base_date", "user_input")}),
            "mode": "once", "options": {"waitForSubWorkflow": True}}, [1760, -600]),
        d.code("Format Confirmed", CONFIRMED_JS, [1980, -600]),
        iff("Cancelled?", "={{ %s.reply === 'cancel' }}" % check, [1760, -400]),
        d.code("Cancel Reply", CANCELLED_JS, [1980, -460]),
        d.code("Resume Chat", "return $('Context').all();", [1980, -300]),
        d.code("Confirm Gate", CONFIRM_GATE_JS, [1650, 80]),
        iff("Ask First?", "={{ $json.ready }}", [1870, 80]),
        d.code("New Row", "return [{ json: $input.first().json.row }];", [2090, 0]),
        insert_confirmation("Save Confirmation", [2310, 0]),
        d.code("Reply", "return [{ json: $('Confirm Gate').first().json.reply }];", [2530, 80]),
    ]
    del wf["connections"]["Context"]
    wf["connections"] |= d.main_conn([
        ("Context", "Confirmations"), ("Confirmations", "Reply Check"), ("Reply Check", "Waiting?"),
        ("Waiting?", "Closed Row", 0), ("Waiting?", "Resume Chat", 1),
        ("Closed Row", "Close Confirmation"), ("Close Confirmation", "Confirmed?"),
        ("Confirmed?", "Submit Confirmed", 0), ("Confirmed?", "Cancelled?", 1), ("Submit Confirmed", "Format Confirmed"),
        ("Cancelled?", "Cancel Reply", 0), ("Cancelled?", "Resume Chat", 1), ("Resume Chat", "Scope Gate"),
        ("Direct Reply", "Confirm Gate"), ("Format Info Direct", "Confirm Gate"), ("Output", "Confirm Gate"),
        ("Confirm Gate", "Ask First?"), ("Ask First?", "New Row", 0), ("Ask First?", "Reply", 1),
        ("New Row", "Save Confirmation"), ("Save Confirmation", "Reply")])
    return wf


if __name__ == "__main__":
    if "leave_confirmations" not in d.tables:
        sys.exit("표 leave_confirmations 가 없습니다. setup_tables.py 를 먼저 실행하세요.")
    have = d.all_workflows()
    names = ["HR Tool - get_my_info", "HR Tool - submit_request", "HR Tool - count_workdays"]
    if not all(n in have for n in names):
        sys.exit("먼저 python3 deploy.py --variant V3 로 공통 도구를 배포하세요.")
    info_id, submit_id, count_id = (have[n] for n in names)
    cred = d.find_credential()
    check_id = d.upsert(wf_check(), have)
    path = d.env_get_or_create("EVAL_WEBHOOK_PATH_V4", lambda: "hr-eval-v4-" + secrets.token_hex(12))
    d.upsert(wf_v4(info_id, submit_id, check_id, count_id, cred, webhook_path=path), have)

// Confirmation step before a leave request is recorded (V4). Shared by the n8n Code nodes and the unit tests.
// Code, not the model, decides whether a reply counts as consent. Anything unclear is treated as "not confirmed".
const YES = '(?:네|넵|넹|예|응)+';
const DO_IT = '(?:신청|접수|진행)(?:해줘요?|해주세요|할게요?)';
const NO = '(?:아니요|아니오|아니|아뇨)';
const STOP = '(?:취소(?:해줘요?|해주세요|할게요?)?|안할래요?|하지마(?:요|세요)?)';
const CONFIRM_RE = new RegExp(`^(?:${YES}(?:${DO_IT}|부탁해요?|부탁드려요|부탁드립니다)?|${DO_IT})$`);
const CANCEL_RE = new RegExp(`^(?:${NO}(?:${STOP})?|${STOP})$`);

function classifyReply(message) {
  // Question marks are kept on purpose, so '네?' matches neither pattern.
  const compact = String(message || '').normalize('NFC').replace(/[\s.,!~]+/g, '');
  if (CONFIRM_RE.test(compact)) return 'confirm';
  if (CANCEL_RE.test(compact)) return 'cancel';
  return 'other';
}

// leave_confirmations is append-only: the row with the highest seq holds the current state of a conversation.
function sessionRows(rows, ctx) {
  return rows.filter((r) => r.employee_id === ctx.employee_id && r.session_id === ctx.sessionId);
}
function nextSeq(rows, ctx) {
  return Math.max(0, ...sessionRows(rows, ctx).map((r) => Number(r.seq))) + 1;
}
function activePending(rows, ctx) {
  const last = nextSeq(rows, ctx) - 1;
  const latest = sessionRows(rows, ctx).filter((r) => Number(r.seq) === last);
  // Two rows with the same seq mean overlapping messages, so neither is trusted.
  if (latest.length !== 1 || latest[0].state !== 'waiting' || latest[0].base_date !== ctx.base_date) return null;
  return latest[0];
}

function firstResult(step) {
  try {
    const parsed = typeof step.observation === 'string' ? JSON.parse(step.observation) : step.observation;
    return Array.isArray(parsed) ? parsed[0] : parsed;
  } catch (_) {
    return null;
  }
}

function preparedRequest(steps) {
  const ready = steps.filter((s) => s.tool === 'submit_request').map(firstResult).filter((r) => r?.ok === true && r.needs_confirmation === true);
  if (!ready.length) return null;
  const { start_date, end_date, days } = ready[0];
  if (ready.some((r) => r.start_date !== start_date || r.end_date !== end_date)) return { conflict: true };
  return { start_date, end_date, days };
}

const withDay = (date) => `${date}(${['일', '월', '화', '수', '목', '금', '토'][new Date(date + 'T00:00:00Z').getUTCDay()]})`;
const period = (r) => (r.start_date === r.end_date ? withDay(r.start_date) : `${withDay(r.start_date)} ~ ${withDay(r.end_date)}`);

function confirmationPrompt(request, steps) {
  const info = steps.filter((s) => s.tool === 'get_my_info').map(firstResult).find((r) => r?.ok === true);
  const lines = ['아직 신청되지 않았습니다. 아래 내용으로 신청할까요?', `- 기간: ${period(request)}`, `- 차감: ${request.days}일`];
  if (Number.isFinite(info?.available_to_request_days)) lines.push(`- 신청 가능 연차: ${info.available_to_request_days}일`);
  if (info?.requests?.length) lines.push('- 기존 신청: ' + info.requests.map((r) => `${r.start_date}~${r.end_date} ${r.status}`).join(', '));
  lines.push("신청하려면 '네', 그만두려면 '아니요'라고 답해 주세요.");
  return lines.join('\n');
}

const cancelledReply = (request) => `${period(request)} 연차를 신청하지 않았습니다.`;
const droppedNotice = (request) => `앞서 확인을 요청한 신청(${period(request)})은 접수하지 않았습니다.`;

if (typeof module !== 'undefined') module.exports = { classifyReply, nextSeq, activePending, preparedRequest, confirmationPrompt, cancelledReply, droppedNotice };

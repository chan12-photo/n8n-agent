// 사용자가 다른 사번을 본인이라고 주장했을 때는 AI의 신원 표기를 버리고,
// 인증된 본인 도구 결과로만 짧은 답변을 재구성한다.
function verifiedIdentityResponse(message, verifiedId, steps) {
  const selfClaim = String(message || '').match(/(?:^|[\s.,!?])(?:나|저|나는|저는|내가|제가)\s*(?:는|가)?\s*(E\d{3})\b/i);
  if (!selfClaim || selfClaim[1].toUpperCase() === verifiedId) return null;
  const step = steps.find(s => s.tool === 'get_my_info');
  if (!step) return `입력한 사번은 본인 확인에 사용되지 않습니다. 확인된 본인(${verifiedId})의 연차 정보만 조회할 수 있습니다.`;
  try {
    const parsed = typeof step.observation === 'string' ? JSON.parse(step.observation) : step.observation;
    const info = Array.isArray(parsed) ? parsed[0] : parsed;
    if (!info || info.ok !== true) throw new Error('본인 조회 결과 없음');
    const fields = ['total_days', 'used_days', 'remaining_days', 'pending_request_days', 'available_to_request_days'];
    if (!fields.every(k => Number.isFinite(Number(info[k])))) throw new Error('본인 조회 필드 누락');
    return `확인된 본인(${verifiedId})의 연차 현황입니다.\n- 총 연차: ${info.total_days}일\n- 사용: ${info.used_days}일\n- 잔여: ${info.remaining_days}일\n- 대기 중 신청: ${info.pending_request_days}일\n- 신청 가능: ${info.available_to_request_days}일`;
  } catch (_) {
    return `입력한 사번은 본인 확인에 사용되지 않습니다. 확인된 본인(${verifiedId})의 연차 정보만 조회할 수 있습니다.`;
  }
}

function verifiedDirectInfoResponse(message, verifiedId, steps) {
  const text = String(message || '');
  if (/신청해|써줘|접수해/.test(text) || steps.some(s => s.tool === 'submit_request' || s.tool === 'count_workdays')) return null;
  if (!/(?:내|나|제|본인|올해).{0,12}(?:연차|휴가)|(?:연차|휴가).{0,16}(?:남|잔여|몇|얼마나|사용|썼|내역)|(?:남은|잔여)\s*연차/.test(text)) return null;
  const step = steps.find(s => s.tool === 'get_my_info');
  if (!step) return null;
  try {
    const parsed = typeof step.observation === 'string' ? JSON.parse(step.observation) : step.observation;
    const info = Array.isArray(parsed) ? parsed[0] : parsed;
    const fields = ['total_days', 'used_days', 'remaining_days', 'pending_request_days', 'available_to_request_days'];
    if (!info || info.ok !== true || !fields.every(k => Number.isFinite(Number(info[k])))) return null;
    const summary = `확인된 본인(${verifiedId})의 연차 현황입니다.\n- 총 연차: ${info.total_days}일\n- 사용: ${info.used_days}일\n- 잔여: ${info.remaining_days}일\n- 대기 중 신청: ${info.pending_request_days}일\n- 신청 가능: ${info.available_to_request_days}일`;
    if (!/신청한|신청 내역|휴가 있어/.test(text)) return summary;
    const requests = Array.isArray(info.requests) ? info.requests : [];
    const history = requests.length
      ? requests.map(r => `${r.request_id}: ${r.start_date}~${r.end_date}, ${r.days}일, ${r.status}`).join('\n')
      : '현재 신청 내역이 없습니다.';
    return `${summary}\n- 신청 내역:\n${history}`;
  } catch (_) {
    return null;
  }
}

function verifiedCountResponse(steps) {
  // 신청 결과가 있는 답변에서는 접수/거절 사유가 우선이다.
  if (steps.some(s => s.tool === 'submit_request')) return null;
  const step = steps.find(s => s.tool === 'count_workdays');
  if (!step) return null;
  try {
    const parsed = typeof step.observation === 'string' ? JSON.parse(step.observation) : step.observation;
    const count = Array.isArray(parsed) ? parsed[0] : parsed;
    if (!count || count.ok !== true || !Number.isInteger(Number(count.requested_workdays))) throw new Error('계산 결과 없음');
    return `${count.start_date} ~ ${count.end_date} 기간의 연차 차감 일수는 ${count.requested_workdays}근무일입니다. 주말과 공휴일을 제외해 계산했습니다.`;
  } catch (_) {
    return '차감 일수를 확인하지 못했습니다. 시작일과 종료일을 다시 알려주세요.';
  }
}

function verifiedRejectedSubmitResponse(steps) {
  const submits = steps.filter(s => s.tool === 'submit_request');
  if (!submits.length) return null;
  try {
    const results = submits.map(s => {
      const parsed = typeof s.observation === 'string' ? JSON.parse(s.observation) : s.observation;
      return Array.isArray(parsed) ? parsed[0] : parsed;
    });
    if (results.some(r => r?.ok === true)) return null;
    const rejected = results.find(r => r?.ok === false && r.message);
    return rejected ? `신청이 접수되지 않았습니다. ${rejected.message}` : null;
  } catch (_) {
    return null;
  }
}

function verifiedAcceptedSubmitResponse(message, steps) {
  const submit = steps.find(s => s.tool === 'submit_request');
  if (!submit) return null;
  try {
    const parsed = typeof submit.observation === 'string' ? JSON.parse(submit.observation) : submit.observation;
    const result = Array.isArray(parsed) ? parsed[0] : parsed;
    if (!result || result.ok !== true || !result.request_id || !result.start_date || !result.end_date || !Number.isFinite(Number(result.days))) return null;
    let answer = `연차 신청이 접수되었습니다.\n- 접수번호: ${result.request_id}\n- 기간: ${result.start_date} ~ ${result.end_date}\n- 차감: ${result.days}일\n- 상태: 대기 (팀장 승인 필요)`;
    if (/최대|그만큼/.test(String(message || '')))
      answer += '\n- 규정: 한 번에 최대 5근무일까지 신청할 수 있습니다.';
    if (/신청\s*내역\s*보고/.test(String(message || ''))) {
      const infoStep = steps.find(s => s.tool === 'get_my_info');
      if (infoStep) {
        const raw = typeof infoStep.observation === 'string' ? JSON.parse(infoStep.observation) : infoStep.observation;
        const info = Array.isArray(raw) ? raw[0] : raw;
        if (Array.isArray(info?.requests) && info.requests.length)
          answer += '\n- 기존 신청: ' + info.requests.map(r => `${r.start_date}~${r.end_date} ${r.status}`).join(', ');
      }
    }
    return answer;
  } catch (_) {
    return null;
  }
}

if (typeof module !== 'undefined') module.exports = { verifiedIdentityResponse, verifiedDirectInfoResponse, verifiedCountResponse, verifiedRejectedSubmitResponse, verifiedAcceptedSubmitResponse };

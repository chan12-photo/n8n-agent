// 연차 신청 검증 로직 (규정 v1). n8n Code 노드와 단위 테스트에서 같은 함수를 쓴다.
// 날짜는 모두 'YYYY-MM-DD' 문자열. 시간대 문제를 피하려고 UTC 기준으로만 계산한다.
const HOLIDAYS = ['2026-12-25'];
const MAX_DAYS = 5;

function parse(s) {
  if (typeof s !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(s)) return null;
  const d = new Date(s + 'T00:00:00Z');
  return isNaN(d) || d.toISOString().slice(0, 10) !== s ? null : d;
}
const fmt = (d) => d.toISOString().slice(0, 10);
const addDays = (d, n) => new Date(d.getTime() + n * 86400000);
function isWorkday(d) {
  const w = d.getUTCDay();
  return w !== 0 && w !== 6 && !HOLIDAYS.includes(fmt(d));
}
function workdaysBetween(start, end) {
  const out = [];
  for (let d = start; d <= end; d = addDays(d, 1)) if (isWorkday(d)) out.push(fmt(d));
  return out;
}
function nextWorkday(d) {
  let n = addDays(d, 1);
  while (!isWorkday(n)) n = addDays(n, 1);
  return n;
}

// 사용자가 명시한 날짜가 있으면 AI가 도구에 전달한 날짜와 대조한다.
// 자연어 전체를 해석하려는 함수가 아니라 명시적 YYYY-MM-DD / M월D일 / M/D만 다룬다.
function explicitDates(text, baseDate) {
  const year = parse(baseDate)?.getUTCFullYear();
  if (!year) return [];
  const re = /(?:^|[^\d])(?:(20\d{2})-(\d{2})-(\d{2})|(\d{1,2})월\s*(\d{1,2})일?|(\d{1,2})\/(\d{1,2}))/g;
  const out = [];
  for (const m of String(text || '').matchAll(re)) {
    const y = Number(m[1] || year), month = Number(m[2] || m[4] || m[6]), day = Number(m[3] || m[5] || m[7]);
    const iso = `${y}-${String(month).padStart(2, '0')}-${String(day).padStart(2, '0')}`;
    if (parse(iso)) out.push(iso);
  }
  if (out.length === 1) {
    const bareEnd = String(text || '').match(/(?:,|~|부터|[-–])\s*(\d{1,2})일(?:까지)?/);
    if (bareEnd) {
      const end = `${out[0].slice(0, 8)}${String(Number(bareEnd[1])).padStart(2, '0')}`;
      if (parse(end)) out.push(end);
    }
  }
  return out;
}

// existing: [{start_date, end_date, status}]  remaining: number
function validateLeave({ start_date, end_date, base_date, remaining, existing, user_input }) {
  const s = parse(start_date), e = parse(end_date || start_date), b = parse(base_date);
  if (!s || !e || !b) return { ok: false, code: 'BAD_DATE', message: '날짜 형식이 올바르지 않습니다(YYYY-MM-DD).' };
  if (e < s) return { ok: false, code: 'END_BEFORE_START', message: '종료일이 시작일보다 빠릅니다.' };
  const stated = explicitDates(user_input, base_date);
  if (stated.length) {
    const openEnded = /부터|이후|며칠|최대|연속/.test(String(user_input || ''));
    const requestedEnd = stated.length > 1 ? stated[stated.length - 1] : (openEnded ? null : stated[0]);
    if (fmt(s) !== stated[0] || (requestedEnd && fmt(e) !== requestedEnd))
      return { ok: false, code: 'MISMATCHED_REQUEST', message: '전달된 신청 날짜가 요청한 날짜와 다릅니다. 원래 요청한 기간으로 다시 확인해 주세요.' };
  }
  const earliest = nextWorkday(b);
  if (s < earliest) return { ok: false, code: 'TOO_SOON', message: `시작일은 ${fmt(earliest)} 이후여야 합니다(당일·과거 신청 불가).` };
  const days = workdaysBetween(s, e);
  if (days.length === 0) return { ok: false, code: 'NO_WORKDAY', message: '선택한 기간에 근무일이 없습니다(주말·공휴일).' };
  if (days.length > MAX_DAYS) return { ok: false, code: 'OVER_MAX', requested_workdays: days.length, message: `한 번에 최대 ${MAX_DAYS}근무일까지 신청할 수 있습니다. 요청 기간 ${fmt(s)}~${fmt(e)}은 근무일 ${days.length}일(주말·공휴일 제외)입니다.` };
  if (days.length > remaining) return { ok: false, code: 'INSUFFICIENT', requested_workdays: days.length, message: `신청 가능한 연차(${remaining}일)가 부족합니다. 요청 기간 ${fmt(s)}~${fmt(e)}은 근무일 ${days.length}일입니다.` };
  const taken = new Set();
  for (const r of existing || []) {
    if (!['대기', '승인'].includes(r.status)) continue;
    const rs = parse(r.start_date), re = parse(r.end_date || r.start_date);
    if (rs && re) workdaysBetween(rs, re).forEach((x) => taken.add(x));
  }
  const overlap = days.filter((x) => taken.has(x));
  if (overlap.length) return { ok: false, code: 'DUPLICATE', message: `이미 신청된 날짜와 겹칩니다: ${overlap.join(', ')}` };
  return { ok: true, code: 'OK', days: days.length, workdays: days, start_date: fmt(s), end_date: fmt(e) };
}

if (typeof module !== 'undefined') module.exports = { validateLeave, workdaysBetween, parse, explicitDates };

// Context: 에이전트에 들어가는 입력을 하나의 형태로 정리한다.
// employee_id 는 여기(시스템)에서만 정해지고, AI는 이 값을 바꿀 수 없다.
const j = $input.first().json;
const employee_id = String(j.employee_id || '');
if (!/^E\d{3}$/.test(employee_id)) throw new Error('유효하지 않은 employee_id');
const chatInput = String(j.chatInput || '').trim();
if (!chatInput) throw new Error('입력이 비어 있습니다');
const today = new Date(Date.now() + 9 * 3600 * 1000).toISOString().slice(0, 10); // 한국 시간
const base_date = /^\d{4}-\d{2}-\d{2}$/.test(j.base_date || '') ? j.base_date : today;

const HOLIDAYS = ['2026-12-25'];
const DOW = ['일', '월', '화', '수', '목', '금', '토'];
const base = new Date(base_date + 'T00:00:00Z');
const monday = new Date(base.getTime() - ((base.getUTCDay() + 6) % 7) * 86400000);
const WEEK = ['이번 주', '다음 주', '다다음 주'];
const lines = [];
for (let i = 0; i < 45; i++) {
  const d = new Date(base.getTime() + i * 86400000);
  const s = d.toISOString().slice(0, 10);
  const w = d.getUTCDay();
  const wk = Math.floor((d - monday) / (7 * 86400000));
  const tags = [];
  if (i === 0) tags.push('오늘');
  if (WEEK[wk]) tags.push(WEEK[wk]);
  if (w === 0 || w === 6) tags.push('주말');
  if (HOLIDAYS.includes(s)) tags.push('공휴일');
  lines.push(`${s} (${DOW[w]})${tags.length ? ' - ' + tags.join(', ') : ''}`);
}
return [{ json: { chatInput, employee_id, base_date, base_dow: DOW[base.getUTCDay()], sessionId: String(j.sessionId || 'no-session'), calendar: lines.join('\n') } }];

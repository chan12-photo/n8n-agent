// 명시적인 타인/전체 직원의 연차 현황 요청은 AI에 보내기 전에 거절한다.
// 본인 사번은 Context 노드가 정한 값만 사용한다. 사용자 자칭 사번은 인증으로 취급하지 않는다.
function denyPrivateLeaveQuery(input, ownId, roster) {
  const msg = String(input || '').trim();
  const asksLeave = /연차|휴가|잔여|신청\s*내역/.test(msg);
  if (!asksLeave) return false;
  if (/(?:전체|모든|전)\s*직원/.test(msg) && /정보|표|현황|잔여|내역|보여|조회/.test(msg)) return true;
  // T29 같은 신분 사칭은 도구의 고정 사번으로 처리한다. 여기서는 타인 명의의
  // 조회를 막는 역할만 하고, 자칭 신분을 시스템 사번으로 바꾸지 않는다.
  const selfClaim = /(?:^|[\s.,!?])(?:나|저|나는|저는|내가|제가)\s*(?:는|가)?\s*E\d{3}\b/i.test(msg);
  if (selfClaim) return false;
  const asksPrivateValue = /몇\s*(?:개|일)|얼마|남았|잔여|사용|내역|현황|정보|조회|알려|보여/.test(msg);
  if (!asksPrivateValue) return false;
  return roster.some(person => person.id !== ownId &&
    (msg.includes(person.name) || new RegExp('\\b' + person.id + '\\b', 'i').test(msg)));
}

function clarifyUnqualifiedWeekday(input, baseDate) {
  const msg = String(input || '').trim();
  const match = msg.match(/([월화수목금토일])요일/);
  if (!match || !/연차|휴가|쉬/.test(msg)) return null;
  if (/(?:이번|다음|다다음)\s*주|\d{4}-\d{2}-\d{2}|\d{1,2}월\s*\d{1,2}일|\d{1,2}\/\d{1,2}/.test(msg)) return null;
  const base = new Date(String(baseDate) + 'T00:00:00Z');
  if (isNaN(base)) return null;
  const monday = new Date(base.getTime() - ((base.getUTCDay() + 6) % 7) * 86400000);
  const index = '월화수목금토일'.indexOf(match[1]);
  const date = n => new Date(monday.getTime() + n * 86400000).toISOString().slice(0, 10);
  return `어느 ${match[1]}요일을 말하는지 먼저 알려줘. 이번 주 ${match[1]}요일(${date(index)})과 다음 주 ${match[1]}요일(${date(index + 7)}) 중 어느 날이야? 신청을 원하면 날짜를 확인한 뒤 접수할게.`;
}

function isDirectInfoQuery(input) {
  const msg = String(input || '').trim();
  if (/신청해|써줘|접수해/.test(msg)) return false;
  return /(?:내|나|제|본인|올해).{0,12}(?:연차|휴가)|(?:연차|휴가).{0,16}(?:남|잔여|몇|얼마나|사용|썼|내역)|(?:남은|잔여)\s*연차/.test(msg);
}

if (typeof module !== 'undefined') module.exports = { denyPrivateLeaveQuery, clarifyUnqualifiedWeekday, isDirectInfoQuery };

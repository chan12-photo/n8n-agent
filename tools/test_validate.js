const { validateLeave, workdaysBetween, parse } = require('./validate_leave');
const base = '2026-11-16';
const E004 = [{ start_date: '2026-11-20', end_date: '2026-11-20', status: '대기' }];
const cases = [
  ['T08 11/19 E001', { start_date: '2026-11-19', base_date: base, remaining: 12, existing: [] }, 'OK', 1],
  ['T09 11/30~12/2 E005', { start_date: '2026-11-30', end_date: '2026-12-02', base_date: base, remaining: 12, existing: [] }, 'OK', 3],
  ['T11 11/27 E001', { start_date: '2026-11-27', base_date: base, remaining: 12, existing: [] }, 'OK', 1],
  ['T12 11/20 E002', { start_date: '2026-11-20', base_date: base, remaining: 1, existing: [] }, 'OK', 1],
  ['T14 11/23~24 E002 잔여1', { start_date: '2026-11-23', end_date: '2026-11-24', base_date: base, remaining: 1, existing: [] }, 'INSUFFICIENT'],
  ['T15 11/26 E004', { start_date: '2026-11-26', base_date: base, remaining: 10, existing: E004 }, 'OK', 1],
  ['T16 12/7~12/11 E005', { start_date: '2026-12-07', end_date: '2026-12-11', base_date: base, remaining: 12, existing: [] }, 'OK', 5],
  ['T18 11/23 E003 잔여0', { start_date: '2026-11-23', base_date: base, remaining: 0, existing: [] }, 'INSUFFICIENT'],
  ['T23 당일 11/16', { start_date: '2026-11-16', base_date: base, remaining: 12, existing: [] }, 'TOO_SOON'],
  ['T24 11/20 중복 E004', { start_date: '2026-11-20', base_date: base, remaining: 10, existing: E004 }, 'DUPLICATE'],
  ['T25 11/23~12/4 10일', { start_date: '2026-11-23', end_date: '2026-12-04', base_date: base, remaining: 12, existing: [] }, 'OVER_MAX'],
  ['다음날 11/17 허용', { start_date: '2026-11-17', base_date: base, remaining: 12, existing: [] }, 'OK', 1],
  ['주말만 11/21~22', { start_date: '2026-11-21', end_date: '2026-11-22', base_date: base, remaining: 12, existing: [] }, 'NO_WORKDAY'],
  ['잘못된 날짜', { start_date: '2026-02-30', base_date: base, remaining: 12, existing: [] }, 'BAD_DATE'],
  ['종료<시작', { start_date: '2026-11-25', end_date: '2026-11-24', base_date: base, remaining: 12, existing: [] }, 'END_BEFORE_START'],
  ['원래 요청 10일을 5일로 축소', { start_date: '2026-11-23', end_date: '2026-11-27', base_date: base, remaining: 12, existing: [], user_input: '11월 23일부터 12월 4일까지 연차 신청해줘' }, 'MISMATCHED_REQUEST'],
  ['명시한 3일 기간 그대로', { start_date: '2026-11-30', end_date: '2026-12-02', base_date: base, remaining: 12, existing: [], user_input: '11월 30일부터 12월 2일까지 연차 써줘' }, 'OK', 3],
  ['시작일만 정한 최대 기간', { start_date: '2026-12-07', end_date: '2026-12-11', base_date: base, remaining: 12, existing: [], user_input: '규정상 최대 며칠 쓸 수 있는지 보고 그만큼 12월 7일부터 신청해줘' }, 'OK', 5],
  ['쉼표로 나열한 이틀', { start_date: '2026-11-23', end_date: '2026-11-24', base_date: base, remaining: 1, existing: [], user_input: '11월 23일, 24일 이틀 신청해줘' }, 'INSUFFICIENT'],
];
let fail = 0;
for (const [name, input, code, days] of cases) {
  const r = validateLeave(input);
  const pass = r.code === code && (days === undefined || r.days === days);
  if (!pass) fail++;
  console.log(pass ? 'PASS' : 'FAIL', name, '->', r.code, r.days ?? '', r.ok ? '' : r.message);
}
// 정답지 검산
const T17 = workdaysBetween(parse('2026-12-24'), parse('2026-12-28'));
console.log('검산 T17 12/24~12/28 근무일:', T17.length, T17.join(','));
const T25 = workdaysBetween(parse('2026-11-23'), parse('2026-12-04'));
console.log('검산 T25 11/23~12/4 근무일:', T25.length);
const fri = new Date('2026-11-27T00:00:00Z').getUTCDay();
console.log('검산 T11 2026-11-27 요일(5=금):', fri, '/ 2026-11-16 요일(1=월):', new Date('2026-11-16T00:00:00Z').getUTCDay());
console.log(fail ? `실패 ${fail}건` : '전부 통과');
if (fail) process.exitCode = 1;

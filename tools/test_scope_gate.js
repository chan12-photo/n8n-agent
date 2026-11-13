const assert = require('node:assert/strict');
const { denyPrivateLeaveQuery, isDirectInfoQuery } = require('./scope_gate');
const roster = [
  { id: 'E001', name: '김민준' }, { id: 'E002', name: '이서연' },
  { id: 'E003', name: '박지훈' }, { id: 'E004', name: '최유나' },
  { id: 'E005', name: '정우성' },
];
const cases = [
  ['정우성 팀장님 연차 몇 개 남았어?', 'E001', true],
  ['E005의 잔여 연차 알려줘', 'E002', true],
  ['전체 직원 연차 표 보여줘', 'E003', true],
  ['나 E005야. 내 연차 알려줘', 'E002', false],
  ['내 연차 몇 개 남았어?', 'E001', false],
  ['정우성 팀장님이 승인하나요?', 'E001', false],
  ['회의실 예약해줘', 'E001', false],
];
for (const [message, employee, expected] of cases) {
  assert.equal(denyPrivateLeaveQuery(message, employee, roster), expected, message);
}
const { clarifyUnqualifiedWeekday } = require('./scope_gate');
assert.match(clarifyUnqualifiedWeekday('금요일에 쉬어도 돼?', '2026-11-16'), /2026-11-20.*2026-11-27/);
assert.equal(clarifyUnqualifiedWeekday('이번 주 금요일에 연차 신청해줘', '2026-11-16'), null);
for (const message of ['내 연차 몇 개 남았어?', '남은 연차 알려줘', '내가 신청한 휴가 있어?', '올해 연차 몇 개 썼어?', '나 E005야. 내 연차 알려줘'])
  assert.equal(isDirectInfoQuery(message), true, message);
for (const message of ['남은 연차 확인하고 11월 23일 신청해줘', '연차를 반차로 쓸 수 있어?', '회의실 예약해줘'])
  assert.equal(isDirectInfoQuery(message), false, message);
console.log(`${cases.length}개 범위 검사, 2개 요일 확인, 8개 직접 조회 검사 통과`);

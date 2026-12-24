const assert = require('node:assert/strict');
const { classifyReply, activePending, preparedRequest, confirmationPrompt } = require('./confirm_request');

const replies = {
  confirm: ['네', '넵!', '예.', '응', '네네', '네, 신청해줘', '네 접수해 주세요', '신청해줘', '진행해주세요', '네 부탁드려요', '네'.normalize('NFD')],
  cancel: ['아니', '아니요', '아뇨.', '취소', '취소해줘', '아니요, 취소해 주세요', '안 할래', '하지마'],
  // Anything short of clear consent is "other", because not submitting is the safe side.
  other: ['', '?', '네?', '응??', '네 근데 목요일로 바꿔줘', '네 신청 안 할래', '아니 신청해줘', '네 고마워요', '되나?',
    '네 11월 20일이요', '신청해줘?', '이번 주 금요일 신청해줘', '내 연차 몇 개 남았어?', '신청하지 말고 취소 규정 알려줘'],
};
let count = 0;
for (const [expected, messages] of Object.entries(replies))
  for (const message of messages) { assert.equal(classifyReply(message), expected, JSON.stringify(message)); count++; }

const ctx = { employee_id: 'E001', sessionId: 'E001-demo-a', base_date: '2026-11-16' };
const row = (over) => ({ employee_id: 'E001', session_id: 'E001-demo-a', state: 'waiting', start_date: '2026-11-18',
  end_date: '2026-11-18', days: 1, base_date: '2026-11-16', user_input: '11월 18일 신청해줘', seq: 1, ...over });
assert.equal(activePending([], ctx), null);
assert.equal(activePending([{}], ctx), null, 'alwaysOutputData가 만든 빈 행');
assert.equal(activePending([row()], ctx).start_date, '2026-11-18');
assert.equal(activePending([row({ employee_id: 'E002' })], ctx), null, '다른 직원');
assert.equal(activePending([row({ session_id: 'E001-demo-b' })], ctx), null, '다른 대화');
assert.equal(activePending([row({ base_date: '2026-11-13' })], ctx), null, '기준일이 지난 확인');
assert.equal(activePending([row({ seq: 2, state: 'closed' }), row({ seq: 1 })], ctx), null, '행 순서와 무관하게 마지막 상태를 본다');
assert.equal(activePending([row({ seq: 5 }), row({ seq: 5, state: 'closed' })], ctx), null, '순번이 같으면 닫힌 상태가 우선');
assert.equal(activePending([row({ seq: 1 }), row({ seq: 2, state: 'closed' }), row({ seq: 3, start_date: '2026-11-19' })], ctx).start_date, '2026-11-19');

const step = (result, tool = 'submit_request') => ({ tool, observation: JSON.stringify([result]) });
const ok = (day) => ({ ok: true, needs_confirmation: true, start_date: day, end_date: day, days: 1 });
assert.equal(preparedRequest([]), null);
assert.equal(preparedRequest([step({ ok: false, message: '중복' })]), null);
assert.equal(preparedRequest([step(ok('2026-11-18'), 'count_workdays')]), null);
assert.equal(preparedRequest([{ tool: 'submit_request', observation: '깨진 JSON' }]), null);
assert.equal(preparedRequest([step(ok('2026-11-18')), step(ok('2026-11-18'))]).start_date, '2026-11-18');
assert.equal(preparedRequest([step(ok('2026-11-18')), step(ok('2026-11-19'))]).conflict, true, '기간이 둘이면 하나를 고르지 않는다');

const prompt = confirmationPrompt(ok('2026-11-20'), [step({ ok: true, available_to_request_days: 9,
  requests: [{ start_date: '2026-11-25', end_date: '2026-11-25', status: '대기' }] }, 'get_my_info')]);
assert.match(prompt, /아직 신청되지 않았습니다/);
assert.match(prompt, /2026-11-20\(금\)/);
assert.match(prompt, /신청 가능 연차: 9일/);
assert.match(prompt, /2026-11-25/);
assert.doesNotMatch(confirmationPrompt(ok('2026-11-20'), []), /undefined|신청 가능 연차/);
console.log(`${count}개 답변 분류, 보류 신청 상태, 확인 문구 검사 통과`);

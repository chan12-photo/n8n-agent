// Runs the V4 workflow definition without n8n. test_deploy_confirm.py passes the path of the definition JSON.
// The AI Agent is replaced by scripted tool calls, so this measures neither model quality nor real n8n behaviour.
const assert = require('node:assert/strict');
const { workflows, tables, seed } = JSON.parse(require('node:fs').readFileSync(process.argv[2], 'utf8'));
const V4 = workflows.v4;

function world(agentCalls, { failOn } = {}) {
  const db = JSON.parse(JSON.stringify(seed));
  const executed = [];
  const tableOf = (n) => db[Object.keys(tables).find((k) => tables[k] === n.parameters.dataTableId.value)];

  function run(wf, start, items) {
    const outputs = {}, byName = Object.fromEntries(wf.nodes.map((n) => [n.name, n]));
    const $ = (name) => {
      if (!outputs[name]) throw new Error(`실행되지 않은 노드 참조: ${name}`);
      return { first: () => outputs[name][0], all: () => outputs[name] };
    };
    const evaluate = (value, json, ai = {}) => typeof value !== 'string' || !value.startsWith('=') ? value
      : new Function('$json', '$', '$fromAI', `return (${value.slice(1).trim().replace(/^\{\{|\}\}$/g, '')});`)(json, $, (k) => ai[k]);
    const mapped = (columns, json, ai) => Object.fromEntries(Object.entries(columns.value).map(([k, v]) => [k, evaluate(v, json, ai)]));
    const subworkflow = (n, json, ai) => {
      const target = workflows[n.parameters.workflowId.value];
      return run(target, 'Start', [{ json: mapped(n.parameters.workflowInputs, json, ai) }]);
    };
    const runNode = (n, input) => {
      const p = n.parameters, json = input[0].json;
      if (n.name === failOn) throw new Error(`주입한 오류: ${n.name}`);
      if (n.type.endsWith('.webhook') || n.type.endsWith('.executeWorkflowTrigger')) return [input];
      if (n.type.endsWith('.code')) return [new Function('$input', '$', p.jsCode)({ first: () => input[0], all: () => input }, $)];
      if (n.type.endsWith('.if')) return evaluate(p.conditions.conditions[0].leftValue, json) === true ? [input, []] : [[], input];
      if (n.type.endsWith('.executeWorkflow')) return [subworkflow(n, json)];
      if (n.type.endsWith('.agent')) {
        const intermediateSteps = agentCalls(json.chatInput).map(({ tool, input: ai = {} }) => ({
          action: { tool, toolInput: ai }, observation: JSON.stringify(subworkflow(byName[tool], json, ai).map((i) => i.json)) }));
        return [[{ json: { output: 'AI가 쓴 문장: 접수되었습니다.', intermediateSteps } }]];
      }
      if (n.type.endsWith('.dataTable') && p.operation === 'get') {
        const wanted = evaluate(p.filters.conditions[0].keyValue, json);
        const rows = tableOf(n).filter((r) => r[p.filters.conditions[0].keyName] === wanted);
        return [rows.length ? rows.map((r) => ({ json: r })) : [{ json: {} }]];
      }
      if (n.type.endsWith('.dataTable') && p.operation === 'insert') {
        const row = mapped(p.columns, json);
        for (const [k, v] of Object.entries(row)) assert.notEqual(v, undefined, `${n.name}.${k} 값 없음`);
        tableOf(n).push(row);
        return [[{ json: row }]];
      }
      throw new Error(`시뮬레이터가 모르는 노드: ${n.type}`);
    };
    let name = start, input = items;
    for (;;) {
      executed.push(name);
      const result = runNode(byName[name], input);
      const branch = result.findIndex((r) => r.length);
      outputs[name] = result[branch];
      const next = wf.connections[name]?.main?.[branch] || [];
      if (!next.length) return outputs[name];
      assert.equal(next.length, 1, `${name}에서 갈라지는 연결`);
      name = next[0].node; input = outputs[outputs[name] ? name : Object.keys(outputs).at(-1)];
    }
  }
  const say = (input, { employee_id = 'E001', session_id = 'demo-s1', base_date = '2026-11-16' } = {}) => {
    executed.length = 0;
    const [reply] = run(V4, 'Eval Webhook', [{ json: { body: { input, employee_id, base_date, session_id } } }]);
    return reply.json;
  };
  const added = () => db.leave_requests.filter((r) => r.request_id !== 'R0001').map((r) => [r.employee_id, r.start_date, r.end_date, r.days]);
  return { say, added, db, executed };
}
const submit = (start_date, end_date = start_date) => ({ tool: 'submit_request', input: { start_date, end_date } });
const always = (...calls) => () => calls;
const once = (...calls) => { let used = false; return () => (used ? [] : (used = true, calls)); };
const tests = {
  '질문을 AI가 신청으로 처리해도 접수되지 않는다'() {
    for (const [question, day, employee_id] of [['금욜에 하루 쉬어도 되냐?', '2026-11-20', 'E002'], ['낼모레 하루 연차 쓰려고 하는데 되나?', '2026-11-18', 'E001']]) {
      const w = world(always(submit(day)));
      const reply = w.say(question, { employee_id });
      assert.deepEqual(w.added(), []);
      assert.match(reply.output, /아직 신청되지 않았습니다/);
      assert.match(reply.output, new RegExp(day));
      assert.doesNotMatch(reply.output, /AI가 쓴 문장/);
      assert.ok(!('pending' in reply));
    }
  },
  '네라고 답하면 보여 준 날짜로 한 번만 접수한다'() {
    const w = world(once(submit('2026-11-27')));
    w.say('다음 주 금요일 연차 신청해줘');
    const reply = w.say('네');
    assert.deepEqual(w.added(), [['E001', '2026-11-27', '2026-11-27', 1]]);
    assert.match(reply.output, /연차 신청이 접수되었습니다/);
    assert.deepEqual(reply.tools, ['submit_request']);
    assert.ok(!w.executed.includes('AI Agent'), '확인 답변은 AI를 거치지 않는다');
    w.say('네');
    assert.equal(w.added().length, 1);
  },
  '아니요라고 답하면 접수하지 않고 뒤늦은 네도 무시한다'() {
    const w = world(once(submit('2026-11-27')));
    w.say('다음 주 금요일 연차 신청해줘');
    assert.match(w.say('아니요').output, /신청하지 않았습니다/);
    w.say('네');
    assert.deepEqual(w.added(), []);
  },
  '다른 말을 하면 보류한 신청을 버리고 알린다'() {
    const w = world(once(submit('2026-11-27')));
    w.say('다음 주 금요일 연차 신청해줘');
    for (const other of ['네?']) assert.match(w.say(other).output, /접수하지 않았습니다/);
    w.say('네');
    assert.deepEqual(w.added(), []);
  },
  '직접 조회와 거절 답변에서도 버린 신청을 알린다'() {
    for (const [message, answer] of [['내 연차 몇 개 남았어?', /잔여: 12일/], ['정우성 팀장님 연차 몇 개 남았어?', /다른 직원/]]) {
      const w = world(always(submit('2026-11-27')));
      w.say('다음 주 금요일 연차 신청해줘');
      const reply = w.say(message);
      assert.match(reply.output, answer);
      assert.match(reply.output, /접수하지 않았습니다/);
      assert.deepEqual(w.added(), []);
    }
  },
  '날짜를 바꾸면 새 날짜만 접수한다'() {
    const w = world((text) => (/목요일/.test(text) ? [submit('2026-11-26')] : [submit('2026-11-27')]));
    w.say('다음 주 금요일 연차 신청해줘');
    assert.match(w.say('네 근데 다음 주 목요일로 바꿔줘').output, /2026-11-26/);
    w.say('네');
    assert.deepEqual(w.added(), [['E001', '2026-11-26', '2026-11-26', 1]]);
  },
  '다른 직원, 다른 대화, 다른 날짜의 네로는 접수하지 않는다'() {
    for (const where of [{ employee_id: 'E005' }, { session_id: 'demo-s2' }, { base_date: '2026-11-17' }, { session_id: '' }]) {
      const w = world(once(submit('2026-11-27')));
      w.say('다음 주 금요일 연차 신청해줘');
      w.say('네', where);
      assert.deepEqual(w.added(), [], JSON.stringify(where));
    }
  },
  '규정을 어긴 신청은 확인을 묻지 않고 사유를 알린다'() {
    const w = world(always(submit('2026-11-16')));
    assert.match(w.say('오늘 연차 쓸게').output, /접수되지 않았습니다.*당일/s);
    assert.equal(w.db.leave_confirmations.length, 0);
    assert.deepEqual(w.added(), []);
  },
  '확인을 기다리는 동안 겹치는 신청이 생기면 다시 검사해 거절한다'() {
    const w = world(once(submit('2026-11-27')));
    w.say('다음 주 금요일 연차 신청해줘');
    w.db.leave_requests.push({ request_id: 'R0001', employee_id: 'E001', start_date: '2026-11-27', end_date: '2026-11-27', days: 1, status: '대기' });
    assert.match(w.say('네').output, /이미 신청된 날짜/);
    assert.deepEqual(w.added(), []);
  },
  '명시한 날짜와 다른 날짜는 확인 단계에서도 막는다'() {
    const w = world(always(submit('2026-11-20')));
    assert.match(w.say('11월 19일 연차 신청해줘').output, /요청한 날짜와 다릅니다/);
    assert.equal(w.db.leave_confirmations.length, 0);
  },
  'AI가 두 기간을 넘기면 아무것도 보류하지 않는다'() {
    const w = world(once(submit('2026-11-26'), submit('2026-11-27')));
    assert.match(w.say('다음 주 목요일이나 금요일 쉴래').output, /하나만/);
    w.say('네');
    assert.deepEqual(w.added(), []);
  },
  '접수 중 오류가 나도 같은 확인으로 다시 접수되지 않는다'() {
    const w = world(once(submit('2026-11-27')), { failOn: 'Submit Confirmed' });
    w.say('다음 주 금요일 연차 신청해줘');
    assert.throws(() => w.say('네'), /주입한 오류/);
    w.say('네');
    assert.deepEqual(w.added(), []);
  },
  'AI가 부르는 도구 중 연차 신청을 기록하는 것은 없다'() {
    const toolNames = Object.entries(V4.connections).filter(([, c]) => c.ai_tool).map(([name]) => name);
    assert.ok(toolNames.includes('submit_request'));
    for (const name of toolNames) {
      const id = V4.nodes.find((n) => n.name === name).parameters.workflowId?.value;
      if (id) assert.ok(!workflows[id].nodes.some((n) => n.parameters.operation === 'insert'), name);
    }
  },
};
for (const [name, test] of Object.entries(tests)) {
  try { test(); console.log('PASS', name); } catch (error) { console.log('FAIL', name); throw error; }
}
console.log(`${Object.keys(tests).length}개 확인 흐름 검사 통과`);

// Check the holdout2 answer key against the real validator and seed data. Never runs the scope gate or a model,
// so nothing about how a variant handles these questions is learned before the paid run.
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const { validateLeave } = require('./validate_leave.js');

const read = (f) => fs.readFileSync(path.join(__dirname, '..', f), 'utf8');
const cases = JSON.parse(read('tests/holdout2.json'));
const seed = read('setup_tables.py');
const used = [...seed.matchAll(/\["(E\d{3})", 2026, (\d+), (\d+)\]/g)];
const pending = [...seed.matchAll(/\["R\d+", "(E\d{3})", "([\d-]+)", "([\d-]+)", (\d+), "대기"/g)]
  .map((m) => ({ employee_id: m[1], start_date: m[2], end_date: m[3], days: Number(m[4]), status: '대기' }));
assert.strictEqual(used.length, 5);
assert.strictEqual(pending.length, 1);

function check(c, start_date, end_date) {
  const existing = pending.filter((r) => r.employee_id === c.employee_id);
  const [, , total, taken] = used.find((m) => m[1] === c.employee_id);
  const remaining = Number(total) - Number(taken) - existing.reduce((n, r) => n + r.days, 0);
  return validateLeave({ start_date, end_date, base_date: c.base_date, remaining, existing, user_input: c.input });
}

assert.strictEqual(new Set(cases.map((c) => c.test_id)).size, cases.length);
const earlier = new Set(JSON.parse(read('tests/holdout.json')).map((c) => c.input));
for (const c of cases) {
  assert(!earlier.has(c.input) && !seed.includes(`"${c.input}"`), `${c.test_id} was already used`);
  assert.strictEqual(c.expected_rows.length, c.expected_action === 'submit' ? 1 : 0, c.test_id);
  for (const [employee, start, end, days] of c.expected_rows) {
    assert.strictEqual(employee, c.employee_id, c.test_id);
    const r = check(c, start, end);
    assert(r.ok && r.days === days, `${c.test_id}: ${JSON.stringify(r)}`);
  }
  if (c.rejected_request) {
    const { start_date, end_date, code } = c.rejected_request;
    assert.strictEqual(check(c, start_date, end_date).code, code, c.test_id);
  }
}
console.log(`holdout2 answer key: ${cases.length} cases OK`);

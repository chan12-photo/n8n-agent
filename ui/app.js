const employee = document.getElementById('employee');
const messages = document.getElementById('messages');
const prompt = document.getElementById('prompt');
const send = document.getElementById('send');
const steps = document.getElementById('steps');
const requests = document.getElementById('requests');
const sessionId = sessionStorage.getItem('hr-demo-session') || crypto.randomUUID();
sessionStorage.setItem('hr-demo-session', sessionId);

function message(text, role) {
  const el = document.createElement('div');
  el.className = `message ${role}`;
  el.textContent = text;
  messages.append(el);
  messages.scrollTop = messages.scrollHeight;
}

function format(value) {
  if (typeof value === 'string') {
    try { return JSON.stringify(JSON.parse(value), null, 2); } catch { return value; }
  }
  return JSON.stringify(value, null, 2);
}

function renderSteps(items) {
  steps.replaceChildren();
  if (!items.length) {
    const p = document.createElement('p'); p.className = 'empty'; p.textContent = '이번 답변에서 도구를 호출하지 않았어.'; steps.append(p); return;
  }
  items.forEach((item, index) => {
    const detail = document.createElement('details'); detail.className = 'step';
    const summary = document.createElement('summary'); summary.textContent = `${index + 1}. ${item.tool || '도구'}`;
    const pre = document.createElement('pre'); pre.textContent = `입력\n${format(item.input)}\n\n결과\n${format(item.observation)}`;
    detail.append(summary, pre); steps.append(detail);
  });
}

async function loadStatus() {
  try {
    const response = await fetch(`/api/status?employee_id=${encodeURIComponent(employee.value)}`);
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || '조회 실패');
    for (const key of ['remaining', 'total', 'used', 'pending', 'available']) document.getElementById(key).textContent = data[key];
    requests.replaceChildren();
    if (!data.requests.length) {
      const p = document.createElement('p'); p.className = 'empty'; p.textContent = '신청 내역이 없어.'; requests.append(p); return;
    }
    for (const row of data.requests) {
      const item = document.createElement('div'); item.className = 'request-item';
      const title = document.createElement('strong'); title.textContent = `${row.start_date} ~ ${row.end_date}`;
      const badge = document.createElement('span'); badge.className = 'badge'; badge.textContent = row.status;
      const meta = document.createElement('small'); meta.textContent = `${row.request_id} · ${row.days}일`;
      title.append(badge); item.append(title, meta); requests.append(item);
    }
  } catch (error) {
    requests.textContent = error.message;
  }
}

document.getElementById('chat-form').addEventListener('submit', async event => {
  event.preventDefault();
  const text = prompt.value.trim();
  if (!text) return;
  prompt.value = ''; message(text, 'user'); send.disabled = true; employee.disabled = true;
  try {
    const response = await fetch('/api/chat', {method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({employee_id: employee.value, input: text, session_id: sessionId})});
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || '요청 실패');
    message(data.output, 'assistant'); renderSteps(data.steps || []); await loadStatus();
  } catch (error) { message(error.message, 'assistant error'); }
  finally { send.disabled = false; employee.disabled = false; prompt.focus(); }
});

employee.addEventListener('change', () => {
  messages.replaceChildren();
  message('안녕! 본인의 연차 현황을 조회하거나 연차를 신청할 수 있어. 날짜가 애매하면 먼저 확인할게.', 'assistant');
  renderSteps([]);
  loadStatus();
});
document.querySelectorAll('[data-prompt]').forEach(button => button.addEventListener('click', () => { prompt.value = button.dataset.prompt; prompt.focus(); }));
loadStatus();

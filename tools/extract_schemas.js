// n8n 컨테이너 안에서 실행: 필요한 노드 정의만 골라 JSON으로 출력
const { execSync } = require('child_process');
const fs = require('fs');
const files = execSync('find / \\( -path /proc -o -path /sys -o -path /dev \\) -prune -o -type f -path "*/dist/types/nodes.json" -print 2>/dev/null || true', { maxBuffer: 1e8 }).toString().trim().split('\n').filter(Boolean);
const want = /^(n8n-nodes-base\.(dataTable|executeWorkflowTrigger|executeWorkflow|code|manualTrigger|set|if)|@n8n\/n8n-nodes-langchain\.(agent|chainLlm|outputParserStructured|lmChatOpenAi|chatTrigger|toolWorkflow|toolCode|memoryBufferWindow))$/;
const out = { files, nodes: [] };
const seen = new Set();
for (const f of files) {
  let arr; try { arr = JSON.parse(fs.readFileSync(f, 'utf8')); } catch (e) { continue; }
  const pkg = f.includes('langchain') ? '@n8n/n8n-nodes-langchain.' : 'n8n-nodes-base.';
  for (const n of arr) {
    if (!n.name.includes('.')) n.name = pkg + n.name;
    const key = n.name + '@' + JSON.stringify(n.version);
    if (want.test(n.name) && !seen.has(key)) { seen.add(key); out.nodes.push(n); }
  }
}
process.stdout.write(JSON.stringify(out));

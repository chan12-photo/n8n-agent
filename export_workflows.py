"""n8n의 워크플로를 exports/ 폴더에 JSON으로 내려받는다(노드 형식 확인용).
실행: python3 export_workflows.py"""
import json, os, re
from setup_tables import api, HERE

out = os.path.join(HERE, "exports")
os.makedirs(out, exist_ok=True)
res = api("GET", "/workflows?limit=100")
for w in res.get("data", []):
    full = api("GET", f"/workflows/{w['id']}")
    for k in ("shared", "pinData", "staticData"):
        full.pop(k, None)
    fn = re.sub(r"[^\w가-힣-]+", "_", full["name"]) + ".json"
    with open(os.path.join(out, fn), "w", encoding="utf-8") as f:
        json.dump(full, f, ensure_ascii=False, indent=2)
    print("저장:", fn, f"(노드 {len(full.get('nodes', []))}개)")
print("n8n 버전 확인: docker exec n8n n8n --version")

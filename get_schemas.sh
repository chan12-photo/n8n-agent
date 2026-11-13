#!/bin/bash
# n8n 컨테이너에서 필요한 노드 정의만 꺼내 schemas/nodes_needed.json 에 저장한다.
# 실행: bash get_schemas.sh
cd "$(dirname "$0")"
mkdir -p schemas
docker exec n8n n8n --version > schemas/version.txt
echo "n8n 버전: $(cat schemas/version.txt)"
docker exec -i n8n node - < tools/extract_schemas.js > schemas/nodes_needed.json
python3 - <<'PY'
import json
d = json.load(open("schemas/nodes_needed.json"))
print("찾은 정의 파일:", len(d["files"]), "개 / 추출한 노드:", len(d["nodes"]), "개")
for n in d["nodes"]:
    print("  ", n["name"], n["version"])
PY

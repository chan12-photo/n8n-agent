"""데이터 표 4개의 열 타입과 행 수를 확인한다. 실행: python3 check_tables.py"""
from setup_tables import api, existing_tables, TABLES

have = existing_tables()
for name, spec in TABLES.items():
    if name not in have:
        print(f"[없음] {name}")
        continue
    tid = have[name]
    meta = api("GET", f"/data-tables/{tid}")
    cols = {c["name"]: c["type"] for c in meta.get("columns", [])}
    rows = api("GET", f"/data-tables/{tid}/rows?limit=100").get("data", [])
    want = dict(spec["columns"])
    bad = [f"{c}({cols.get(c,'없음')}≠{t})" for c, t in want.items() if cols.get(c) != t]
    print(f"{name}: {len(rows)}행 / 기대 {len(spec['rows'])}행 | 열 타입 {'OK' if not bad else '문제: ' + ', '.join(bad)}")
    if name == "employees":
        for r in rows:
            print("   ", r.get("employee_id"), r.get("name"), r.get("department"), r.get("role"))

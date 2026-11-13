"""평가 전 데이터 초기화: leave_requests 를 초기 상태(R0001 한 줄)로 되돌린다.
실행: python3 reset_data.py   (leave_balance 는 '대기' 신청으로는 바뀌지 않으므로 건드리지 않는다)"""
import json, time, urllib.parse
from setup_tables import api, existing_tables, TABLES

_tid = None
def rows():
    global _tid
    _tid = _tid or existing_tables()["leave_requests"]
    return api("GET", f"/data-tables/{_tid}/rows?limit=250").get("data", [])

def reset():
    deleted = 0
    for _ in range(6):
        cur = rows()
        extra = [r for r in cur if r.get("request_id") != "R0001"]
        for r in extra:
            f = json.dumps({"type": "and", "filters": [{"columnName": "request_id", "condition": "eq", "value": r["request_id"]}]})
            api("DELETE", f"/data-tables/{_tid}/rows/delete?filter=" + urllib.parse.quote(f))
        deleted += len(extra)
        if not any(r.get("request_id") == "R0001" for r in cur):
            names = [c for c, _ in TABLES["leave_requests"]["columns"]]
            api("POST", f"/data-tables/{_tid}/rows", {"data": [dict(zip(names, TABLES["leave_requests"]["rows"][0]))], "returnType": "count"})
        time.sleep(0.15)
        current = rows()
        if len(current) == 1 and current[0].get("request_id") == "R0001":
            return deleted
    raise RuntimeError("leave_requests 초기 상태를 확인하지 못했습니다.")

if __name__ == "__main__":
    n = reset()
    print(f"삭제 {n}행 → 현재:", [r.get("request_id") for r in rows()])

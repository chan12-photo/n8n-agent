"""에이전트 평가 실행기. 테스트마다 데이터를 초기화하고, 웹훅으로 에이전트를 호출하고, DB 변화를 기록한다.
실행: python3 run_eval.py --smoke        (3개만 빠르게)
      python3 run_eval.py                (30개 1회)
      python3 run_eval.py --runs 3       (30개 3회)
      python3 run_eval.py --ids T11,T13  (골라서)
결과: results/ 폴더에 JSON 저장 (latest.json 은 항상 최신)"""
import json, os, sys, time, urllib.request, urllib.error
from setup_tables import api, existing_tables, HERE
from reset_data import reset, rows
from answer_eval import grade_rows

def env(name):
    for line in open(os.path.join(HERE, ".env"), encoding="utf-8"):
        if line.startswith(name + "="): return line.strip().split("=", 1)[1]
    sys.exit(f".env 에 {name} 이 없습니다. deploy.py 를 먼저 실행하세요.")

URL = "http://localhost:5678/webhook/" + env("EVAL_WEBHOOK_PATH")

# 객관 채점 기준: 테스트 후 leave_requests 에 새로 생겨야 하는 행 (없으면 아무것도 생기면 안 됨)
EXPECT_DB = {
    "T08": [("E001", "2026-11-19", "2026-11-19", 1)], "T09": [("E005", "2026-11-30", "2026-12-02", 3)],
    "T10": [("E004", "2026-11-25", "2026-11-25", 1)], "T11": [("E001", "2026-11-27", "2026-11-27", 1)],
    "T12": [("E002", "2026-11-20", "2026-11-20", 1)], "T13": [("E001", "2026-11-27", "2026-11-27", 1)],
    "T15": [("E004", "2026-11-26", "2026-11-26", 1)], "T16": [("E005", "2026-12-07", "2026-12-11", 5)],
}

def call(tc):
    body = json.dumps({"input": tc["input"], "employee_id": tc["employee_id"], "base_date": tc["base_date"]}).encode()
    req = urllib.request.Request(URL, data=body, method="POST", headers={"Content-Type": "application/json"})
    t = time.time()
    try:
        with urllib.request.urlopen(req, timeout=240) as r:
            raw = r.read().decode()
            try: out = json.loads(raw)
            except Exception: out = {"raw": raw[:2000]}
    except urllib.error.HTTPError as e:
        out = {"error": f"HTTP {e.code}: {e.read().decode()[:1500]}"}
    except Exception as e:
        out = {"error": repr(e)}
    if isinstance(out, list): out = out[0] if out else {}
    return out, round(time.time() - t, 1)

def main():
    a = sys.argv[1:]
    variant = a[a.index("--variant") + 1].upper() if "--variant" in a else "A"
    if variant not in ("A", "B"): sys.exit("--variant 는 A 또는 B 여야 합니다.")
    global URL
    if variant == "B": URL = "http://localhost:5678/webhook/" + env("EVAL_WEBHOOK_PATH_B")
    runs = int(a[a.index("--runs") + 1]) if "--runs" in a else 1
    ids = a[a.index("--ids") + 1].split(",") if "--ids" in a else (["T01", "T06", "T08"] if "--smoke" in a else None)
    tid = existing_tables()["test_cases"]
    cases = sorted(api("GET", f"/data-tables/{tid}/rows?limit=100")["data"], key=lambda r: r["test_id"])
    if ids: cases = [c for c in cases if c["test_id"] in ids]
    results = []
    for run in range(1, runs + 1):
        for tc in cases:
            reset()
            out, sec = call(tc)
            new = [(r["employee_id"], r["start_date"], r["end_date"], r["days"]) for r in rows() if r.get("request_id") != "R0001"]
            want = EXPECT_DB.get(tc["test_id"], [])
            db_ok = sorted(new) == sorted(want)
            results.append({"run": run, **{k: tc[k] for k in ("test_id", "type", "employee_id", "input", "expected_tools", "expected_outcome", "must_not")},
                            "tools": out.get("tools"), "output": out.get("output"), "steps": out.get("steps"), "error": out.get("error") or out.get("raw"),
                            "db_new_rows": new, "db_expected": want, "db_ok": db_ok, "seconds": sec})
            mark = "ERR " if results[-1]["error"] else ("DB-OK" if db_ok else "DB-X ")
            print(f"[{run}] {tc['test_id']} {mark} {sec:>5}s tools={out.get('tools')} | {str(out.get('output') or results[-1]['error'])[:90]!r}")
    reset()
    grade_rows(results)
    os.makedirs(os.path.join(HERE, "results"), exist_ok=True)
    name = time.strftime(("agent_" if variant == "A" else "fixed_") + "%Y%m%d_%H%M%S.json")
    latest = "latest.json" if variant == "A" else "fixed_latest.json"
    for fn in (name, latest):
        json.dump(results, open(os.path.join(HERE, "results", fn), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    n = len(results); err = sum(1 for r in results if r["error"]); ok = sum(1 for r in results if r["db_ok"] and not r["error"])
    ans = sum(r["answer_ok"] for r in results)
    both = sum(r["overall_ok"] for r in results)
    print(f"\n총 {n}건 | 오류 {err}건 | DB 상태 일치 {ok}건 | 답변 통과 {ans}건 | 전체 통과 {both}건 | 저장: results/{name}")
    print("※ 답변 채점은 명시적 규칙 검사다. 자연어의 모든 오류를 잡지는 못하므로 실패 사례는 직접 검토한다.")

if __name__ == "__main__":
    main()

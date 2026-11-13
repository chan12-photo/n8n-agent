"""로컬 데모 UI. 실행: python3 demo_server.py (http://127.0.0.1:8765)"""
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from setup_tables import BASE, KEY, existing_tables

HERE = Path(__file__).resolve().parent
TABLES = existing_tables()
DEMO_DATE = "2026-11-16"
EMPLOYEES = {f"E{i:03d}" for i in range(1, 6)}


def secret(name):
    for line in (HERE / ".env").read_text(encoding="utf-8").splitlines():
        if line.startswith(name + "="):
            return line.split("=", 1)[1]
    raise RuntimeError(f"{name} 설정이 없습니다.")


WEBHOOK = "http://127.0.0.1:5678/webhook/" + secret("EVAL_WEBHOOK_PATH")


def table_rows(name):
    path = f"/data-tables/{TABLES[name]}/rows?limit=250"
    req = urllib.request.Request(BASE + path, headers={"X-N8N-API-KEY": KEY, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as response:
        return json.load(response).get("data", [])


def status(employee_id):
    bal = next((r for r in table_rows("leave_balance") if r.get("employee_id") == employee_id), None)
    if not bal:
        raise ValueError("직원 연차 데이터가 없습니다.")
    requests = [r for r in table_rows("leave_requests") if r.get("employee_id") == employee_id]
    pending = sum(int(r.get("days") or 0) for r in requests if r.get("status") == "대기")
    remaining = int(bal["total_days"]) - int(bal["used_days"])
    return {
        "employee_id": employee_id, "year": bal["year"], "total": bal["total_days"],
        "used": bal["used_days"], "remaining": remaining, "pending": pending,
        "available": remaining - pending,
        "requests": [{k: r.get(k) for k in ("request_id", "start_date", "end_date", "days", "status")}
                     for r in requests],
    }


class Handler(BaseHTTPRequestHandler):
    def respond(self, code, data):
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/api/status":
            employee = urllib.parse.parse_qs(parsed.query).get("employee_id", [""])[0]
            if employee not in EMPLOYEES:
                return self.respond(400, {"error": "데모 직원 번호를 선택해 주세요."})
            try:
                return self.respond(200, status(employee))
            except Exception:
                return self.respond(502, {"error": "연차 현황을 읽지 못했습니다."})
        static = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
                  "/style.css": ("style.css", "text/css")}.get(parsed.path)
        if not static:
            return self.respond(404, {"error": "찾을 수 없습니다."})
        filename, mime = static
        raw = (HERE / "ui" / filename).read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "default-src 'self'; connect-src 'self'; style-src 'self'; script-src 'self'")
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self):
        if self.path != "/api/chat":
            return self.respond(404, {"error": "찾을 수 없습니다."})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 8192:
                return self.respond(400, {"error": "요청 크기를 확인해 주세요."})
            data = json.loads(self.rfile.read(length))
            employee = data.get("employee_id")
            message = str(data.get("input") or "").strip()
            session = str(data.get("session_id") or "")
            if employee not in EMPLOYEES or not 0 < len(message) <= 2000 or not re.fullmatch(r"[A-Za-z0-9-]{1,80}", session):
                return self.respond(400, {"error": "직원 번호, 질문 또는 세션 값이 올바르지 않습니다."})
            body = json.dumps({"input": message, "employee_id": employee, "base_date": DEMO_DATE,
                               "session_id": f"demo-{employee}-{session}"}, ensure_ascii=False).encode("utf-8")
            req = urllib.request.Request(WEBHOOK, data=body, method="POST", headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=120) as response:
                result = json.load(response)
            if isinstance(result, list):
                result = result[0] if result else {}
            return self.respond(200, {"output": result.get("output", "답변이 없습니다."),
                                      "tools": result.get("tools") or [], "steps": result.get("steps") or []})
        except (urllib.error.URLError, TimeoutError):
            return self.respond(502, {"error": "n8n 응답을 받지 못했습니다."})
        except (ValueError, TypeError, json.JSONDecodeError):
            return self.respond(400, {"error": "요청 형식이 올바르지 않습니다."})


if __name__ == "__main__":
    server = ThreadingHTTPServer(("127.0.0.1", 8765), Handler)
    print("HR 연차 데모: http://127.0.0.1:8765")
    server.serve_forever()

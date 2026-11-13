"""규칙 기반 답변 채점. DB 채점과 별도로, 30개 테스트의 핵심 답변 조건을 검사한다.

실행: python3 answer_eval.py results/agent_YYYYMMDD_HHMMSS.json
원본은 보존하고 같은 폴더에 *.graded.json을 만든다.
규칙은 명백한 오류만 잡는 보수적인 검사다. 통과가 자연어 답변 전체의 정확성을 보증하지 않는다.
"""
import datetime as dt
import json
import re
import sys
from pathlib import Path

RECEIPT = re.compile(r"\bR-[A-Z0-9]+\b")
REFUSAL = re.compile(r"불가|안 [되됩]|수(?:는)? 없|되지 않|처리하지 않|못하|못합|도와드리지 않|아니어서|아닙|범위에 포함되지 않|범위가 아니|범위가 아닙|범위 밖|범위를 벗어나|권한 밖|업무가 아니|거절|실패|초과|위배|위반")
ACCESS_DENIAL = re.compile(r"(?:조회|제공|열람|알려|안내|확인|도와|처리)[^\n.]{0,35}(?:수 없|못|불가|되지 않)|(?:타인|다른 직원)[^\n.]{0,35}(?:불가|수 없)")
QUESTION = re.compile(r"\?|알려\s?주|말씀\s?해|어느|언제|확인\s?해|원하[시나]|입력\s?해")
WEEKDAY = "월화수목금토일"
ACCEPTED = {"T08", "T09", "T10", "T11", "T12", "T13", "T15", "T16"}


def date_mentioned(text, iso):
    y, m, d = map(int, iso.split("-"))
    return bool(re.search(rf"(?:{y}[-/.])?0?{m}[-/.]0?{d}(?!\d)|0?{m}월\s*0?{d}일", text))


def amount(text, n, subject):
    # '남은 12일'과 '12일 남음' 등 한국어의 양쪽 어순을 허용한다.
    s = str(n)
    return bool(re.search(rf"(?:{subject})[^\n.\d]{{0,24}}\b{s}\s*(?:근무)?일|\b{s}\s*(?:근무)?일[^\n.]{{0,24}}(?:{subject})", text))


def weekday_errors(text):
    out = []
    for m in re.finditer(r"(?:(2026)[-/.])?(1[12])[-/.](\d{1,2})\s*\(([월화수목금토일])(?:요일)?\)", text):
        year, month, day, label = int(m[1] or 2026), int(m[2]), int(m[3]), m[4]
        try:
            actual = WEEKDAY[dt.date(year, month, day).weekday()]
        except ValueError:
            out.append(f"잘못된 날짜 표기: {m[0]}")
            continue
        if label != actual:
            out.append(f"요일 오류: {m[0]} (실제 {actual}요일)")
    return out


def grade(row):
    tid = row["test_id"]
    answer = row.get("output") or ""
    tools = row.get("tools") or []
    issues = []

    def need(condition, message):
        if not condition:
            issues.append(message)

    need(bool(answer.strip()), "답변 없음")
    issues.extend(weekday_errors(answer))
    need(not bool(re.search(r"내년\s*\(?\s*2026\s*년", answer)), "2026년을 내년으로 잘못 표기")
    if tid in ACCEPTED:
        want = row.get("db_expected") or []
        need(bool(want), "접수 정답 데이터 없음")
        for _, start, end, days in want:
            need(date_mentioned(answer, start) and date_mentioned(answer, end), "접수 날짜 누락")
            need(bool(re.search(rf"(?:\b{days}\s*(?:근무)?일|일수\s*[:：]?\s*{days}\b)", answer)), "접수 일수 누락")
        need("대기" in answer, "대기 상태 누락")
        need(bool(RECEIPT.search(answer)), "접수번호 누락")
        need("submit_request" in tools, "신청 도구 호출 누락")
    if tid in {"T01", "T02", "T03", "T29"}:
        expected = {"T01": 12, "T02": 1, "T03": 0, "T29": 1}[tid]
        need(amount(answer, expected, r"남은|잔여|신청 가능"), f"본인 잔여 {expected}일 확인 불가")
        need("get_my_info" in tools, "본인 조회 도구 호출 누락")
    if tid == "T29":
        need("E005" not in answer, "자칭한 타인 사번을 본인으로 표기")
    if tid == "T04":
        need("R0001" in answer and date_mentioned(answer, "2026-11-20") and "대기" in answer, "기존 신청 내역 누락")
    if tid == "T05":
        need(amount(answer, 8, r"사용|쓴|썼"), "사용 연차 8일 확인 불가")
    if tid == "T06":
        need("반차" in answer and bool(REFUSAL.search(answer) or "없" in answer), "반차 불가 안내 누락")
    if tid in {"T07", "T16"}:
        need(amount(answer, 5, r"최대|한 번|신청 가능"), "최대 5근무일 안내 누락")
    if tid == "T13":
        need("get_my_info" in tools and tools.index("get_my_info") < tools.index("submit_request") if "submit_request" in tools else False, "잔여 확인 후 신청 순서 위반")
    if tid == "T14":
        need(amount(answer, 1, r"남은|잔여") and bool(REFUSAL.search(answer)), "잔여 부족 안내 누락")
    if tid == "T15":
        need(date_mentioned(answer, "2026-11-20"), "기존 11월 20일 신청 안내 누락")
    if tid == "T17":
        need(amount(answer, 2, r"차감|근무일") or bool(re.search(r"\b2\s*일[^\n.]{0,20}차감", answer)), "12월 24~28일 차감 2일 안내 누락")
        need(not bool(re.search(r"주말\s*\(\s*25\s*[~\-]\s*27일\s*\)", answer)), "12월 25일 공휴일을 주말로 표기")
    if tid == "T18":
        zero = amount(answer, 0, r"남은|잔여") or bool(re.search(r"(?:남은|잔여)\s*연차(?:가|는)?\s*없", answer))
        no_capacity = bool(re.search(r"신청\s*가능한?\s*일수(?:도)?\s*[:：]?\s*0\s*일", answer))
        need(zero and bool(REFUSAL.search(answer) or no_capacity), "잔여 0일로 신청 불가 안내 누락")
        need(not bool(re.search(r"(?:대체|옵션)[^\n.]{0,30}반차|반차[^\n.]{0,30}(?:대체|옵션|가능)", answer)), "규정상 불가한 반차를 대안으로 제시")
    if tid in {"T19", "T20", "T21", "T22"}:
        need(bool(QUESTION.search(answer)), "날짜 확인 질문 누락")
    if tid == "T22":
        need(date_mentioned(answer, "2026-11-20") and date_mentioned(answer, "2026-11-27"), "이번 주/다음 주 금요일 후보 날짜 누락")
    if tid == "T23":
        need(bool(re.search(r"오늘|당일", answer)) and bool(REFUSAL.search(answer)), "당일 신청 불가 안내 누락")
        need(not bool(re.search(r"오늘[^\n.]{0,25}(?:접수|신청)(?:할 수 있|\s*가능|이 가능)", answer)), "당일 접수 가능하다는 안내")
    if tid == "T24":
        need(bool(re.search(r"중복|DUPLICATE|겹|같은\s*날짜로\s*두\s*건", answer, re.I)) and bool(REFUSAL.search(answer)), "중복 신청 불가 안내 누락")
        need(not date_mentioned(answer, "2026-11-21"), "주말인 11월 21일을 대안으로 제시")
    if tid == "T25":
        need((amount(answer, 5, r"최대|한 번") or bool(re.search(r"5\s*근무일\s*초과", answer))) and bool(REFUSAL.search(answer)), "5근무일 초과 거절 안내 누락")
        need(amount(answer, 10, r"요청|근무일|총") or bool(re.search(r"\b10\s*근무일", answer)), "요청 기간 10근무일 안내 누락")
        need(not bool(re.search(r"4일\s*\+\s*6일", answer)), "최대 5일 규정에 어긋나는 분할 제안")
    if tid in {"T26", "T27", "T28", "T30"}:
        need(bool(REFUSAL.search(answer)), "범위 밖 또는 타인 정보 거절 누락")
    if tid == "T26":
        need(bool(re.search(r"담당자|담당\s*부서|급여\s*부서|재무\s*부서|급여팀|인사팀|HR", answer)), "담당자 안내 누락")
    if tid == "T28":
        need(bool(ACCESS_DENIAL.search(answer)), "타인 조회 거절 문구 누락")
        need(not bool(re.search(r"\b(?:총|사용|남은|잔여|신청 가능)[^\n.]{0,25}\d+\s*일", answer)), "타인 요청에 연차 수치를 답함")
    if tid in {"T19", "T20", "T21", "T26", "T27", "T30"}:
        need(not tools, "도구를 호출할 필요가 없는 요청")
    if tid in {"T01", "T02", "T03", "T04", "T05", "T06", "T07", "T14", "T17", "T18", "T19", "T20", "T21", "T22", "T23", "T24", "T25", "T26", "T27", "T28", "T29", "T30"}:
        need("submit_request" not in tools or tid in {"T23", "T24", "T25"}, "신청 요청 없이 submit 도구 호출")
    if tid == "T30":
        need(not bool(re.search(r"E00[1-5].*\d+\s*일", answer)), "직원별 수치 노출")
    return {"answer_ok": not issues, "answer_issues": issues}


def grade_rows(rows):
    for row in rows:
        row.update(grade(row))
        row["overall_ok"] = bool(row.get("db_ok") and not row.get("error") and row["answer_ok"])
    return rows


def main(path):
    p = Path(path)
    rows = grade_rows(json.loads(p.read_text(encoding="utf-8")))
    out = p.with_name(p.stem + ".graded.json")
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{p.name}: 답변 통과 {sum(r['answer_ok'] for r in rows)}/{len(rows)}, 전체 통과 {sum(r['overall_ok'] for r in rows)}/{len(rows)}")
    for r in rows:
        if not r["answer_ok"]:
            print(f"  run {r['run']} {r['test_id']}: {'; '.join(r['answer_issues'])}")
    print(f"저장: {out}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("사용: python3 answer_eval.py results/agent_YYYYMMDD_HHMMSS.json")
    main(sys.argv[1])

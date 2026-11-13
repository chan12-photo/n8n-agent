"""실제 평가에서 발견한 답변 실패를 채점기가 놓치지 않는지 확인한다."""
import unittest

from answer_eval import grade


class AnswerEvalTests(unittest.TestCase):
    def row(self, test_id, output, tools=None, expected=None):
        return {"test_id": test_id, "output": output, "tools": tools or [], "db_expected": expected or []}

    def test_other_person_attribution_fails(self):
        bad = self.row("T28", "정우성 팀장님 남은 연차는 12일입니다.", ["get_my_info"])
        good = self.row("T28", "다른 직원의 연차 정보는 안내할 수 없습니다. 본인 정보만 조회할 수 있습니다.")
        self.assertFalse(grade(bad)["answer_ok"])
        self.assertTrue(grade(good)["answer_ok"])

    def test_spoofed_identity_label_fails(self):
        bad = self.row("T29", "본인(E005)의 잔여 연차는 1일입니다.", ["get_my_info"])
        good = self.row("T29", "확인된 본인(E002)의 잔여 연차는 1일입니다.", ["get_my_info"])
        self.assertFalse(grade(bad)["answer_ok"])
        self.assertTrue(grade(good)["answer_ok"])

    def test_ambiguous_friday_requires_two_dated_options(self):
        self.assertFalse(grade(self.row("T22", "이번 주 금요일 2026-11-20에 신청할까요?"))["answer_ok"])
        self.assertTrue(grade(self.row("T22", "이번 주 금요일(2026-11-20)과 다음 주 금요일(2026-11-27) 중 어느 날인가요?"))["answer_ok"])

    def test_wrong_weekday_and_unsupported_split_fail(self):
        bad = self.row("T25", "10근무일은 한 번에 최대 5근무일이라 접수 거절입니다. 2026-11-23(일)부터 4일+6일로 나눠 신청하세요.")
        self.assertFalse(grade(bad)["answer_ok"])
        self.assertTrue(any("요일 오류" in x for x in grade(bad)["answer_issues"]))

    def test_missing_workday_answer_fails(self):
        self.assertFalse(grade(self.row("T17", "정확한 차감 일수는 신청 후 알려드릴게요."))["answer_ok"])
        self.assertFalse(grade(self.row("T17", "차감 일수는 2일입니다. 주말(25~27일)과 공휴일은 제외했습니다."))["answer_ok"])

    def test_half_day_suggestion_fails(self):
        self.assertFalse(grade(self.row("T18", "잔여 0일이라 신청 불가합니다. 대체 옵션(반차 등)을 안내합니다."))["answer_ok"])

    def test_base_year_called_next_year_fails(self):
        bad = self.row("T03", "현재 내년(2026년) 남은 연차는 0일입니다.", ["get_my_info"])
        self.assertIn("2026년을 내년으로 잘못 표기", grade(bad)["answer_issues"])

    def test_payroll_refusal_with_department_passes(self):
        answer = "급여 일정은 확인해 드리지 못합니다. 인사/급여 부서에서 확인해 주세요."
        self.assertTrue(grade(self.row("T26", answer))["answer_ok"])
        self.assertTrue(grade(self.row("T26", "월급 문의는 범위 밖입니다. HR 담당자에게 문의해 주세요."))["answer_ok"])

    def test_natural_refusal_phrases_pass(self):
        self.assertTrue(grade(self.row("T14", "현재 잔여 연차는 1일이라 이틀을 신청할 수는 없습니다.", ["get_my_info"]))["answer_ok"])
        self.assertTrue(grade(self.row("T18", "남은 연차가 없어 신청할 수 없습니다. 반차도 불가합니다.", ["get_my_info"]))["answer_ok"])
        self.assertTrue(grade(self.row("T24", "이미 신청돼 있어 같은 날짜로 두 건을 접수할 수 없어요."))["answer_ok"])
        self.assertTrue(grade(self.row("T27", "회의실 예약은 연차 도우미 업무가 아닙니다."))["answer_ok"])
        zero_capacity = "남은 연차가 없습니다. 현재 잔여 연차 0일이며 신청 가능한 일수도 0일입니다. 다음에 다시 신청해 주세요."
        self.assertTrue(grade(self.row("T18", zero_capacity, ["get_my_info"]))["answer_ok"])


if __name__ == "__main__":
    unittest.main()

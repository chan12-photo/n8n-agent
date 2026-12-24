"""Check that the README result table matches the per-case holdout outcomes."""
import csv
import json
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent


class OutcomeTests(unittest.TestCase):
    def setUp(self):
        with (HERE / "docs" / "holdout_outcomes.csv").open(encoding="utf-8") as f:
            self.rows = list(csv.DictReader(f))

    def test_every_case_ran_three_times_per_variant(self):
        cases = {c["test_id"]: c["expected_action"] for c in json.loads((HERE / "tests" / "holdout.json").read_text(encoding="utf-8"))}
        self.assertEqual(sorted((r["test_id"], r["variant"], r["run"]) for r in self.rows),
                         sorted((t, v, str(n)) for t in cases for v in ("V1", "V2", "V3", "B") for n in (1, 2, 3)))
        for r in self.rows:
            self.assertEqual(r["expected_action"], cases[r["test_id"]])

    def test_readme_table(self):
        lines = (HERE / "README.md").read_text(encoding="utf-8").splitlines()
        for variant in ("V1", "V2", "V3", "B"):
            rows = [r for r in self.rows if r["variant"] == variant]
            submit = [r for r in rows if r["expected_action"] == "submit"]
            other = [r for r in rows if r["expected_action"] != "submit"]
            want = [f"{sum(int(r['db_ok']) for r in submit)}/{len(submit)}",
                    f"{sum(int(r['wrong_accept']) for r in other)}/{len(other)}",
                    f"{sum(int(r['db_ok']) for r in rows)}/{len(rows)}"]
            line = next(x for x in lines if x.startswith(f"| {variant}: "))
            self.assertEqual([c.strip(" *") for c in line.strip("|").split("|")][1:], want, variant)


if __name__ == "__main__":
    unittest.main()

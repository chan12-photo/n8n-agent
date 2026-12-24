"""Write per-case holdout outcomes from the git-ignored raw results so the README table can be checked.
Usage: python3 export_outcomes.py
"""
import csv
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "docs" / "holdout_outcomes.csv"
FIELDS = ["test_id", "variant", "run", "expected_action", "db_ok", "wrong_accept", "new_rows", "tools", "route", "git_head"]


def main():
    rows = []
    for variant in ("V1", "V2", "V3", "B"):
        data = json.loads((HERE / "results" / f"holdout_{variant}.json").read_text(encoding="utf-8"))
        for r in data["results"]:
            rows.append({**{k: r[k] for k in FIELDS if k not in ("db_ok", "wrong_accept", "new_rows", "tools")},
                         "db_ok": int(r["db_ok"]), "wrong_accept": int(r["wrong_accept"]),
                         "new_rows": "; ".join(f"{s}~{e} ({n})" for _, s, e, n in r["db_new_rows"]),
                         "tools": " ".join(r["tools"])})
    rows.sort(key=lambda r: (r["test_id"], ["V1", "V2", "V3", "B"].index(r["variant"]), r["run"]))
    with OUT.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(f"{OUT.relative_to(HERE)}: {len(rows)} rows")


if __name__ == "__main__":
    main()

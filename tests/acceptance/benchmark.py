"""Time the local HTTP review on the acceptance set. Run with the local site active."""
import csv
import json
import statistics
import subprocess
from pathlib import Path
from time import perf_counter

from run_tests import CASES, FIXTURES, SCENARIOS


def measure(part, drawing, spec):
    start = perf_counter()
    output = subprocess.check_output([
        "curl", "-fsS", "--max-time", "65",
        "-F", f"part={part}", "-F", f"drawing=@{FIXTURES / drawing}.pdf",
        "-F", f"request=@{FIXTURES / spec}.docx", "http://127.0.0.1:8765/api/review/documents",
    ])
    return json.loads(output)["status"], round((perf_counter() - start) * 1000)


def main():
    cases = [(c.filename, "Вал 1", "drawing", c.filename, c.status) for c in CASES]
    cases.extend((c.name, c.part, c.drawing, c.spec, c.status) for c in SCENARIOS)
    rows = []
    for repeat in range(1, 4):
        for name, part, drawing, spec, expected in cases:
            result, elapsed = measure(part, drawing, spec)
            target = "ready_for_review" if expected == "ok" else "blocked"
            rows.append([repeat, name, target, result, elapsed])
    target_file = Path(__file__).resolve().parents[2] / "docs" / "Замеры.csv"
    target_file.parent.mkdir(exist_ok=True)
    with target_file.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream, delimiter=";")
        writer.writerow(["Повтор", "Сценарий", "Ожидание", "Результат", "Время, мс"])
        writer.writerows(rows)
    print(len(rows), statistics.median(row[-1] for row in rows), sum(row[2] == "blocked" for row in rows))
    if any(row[2] != row[3] for row in rows):
        raise SystemExit("Проверьте расхождения в отчёте")


if __name__ == "__main__":
    main()

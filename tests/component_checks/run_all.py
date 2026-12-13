# -*- coding: utf-8 -*-
"""Единый раннер автотестов «Сверка чертёж/ТЗ».

Запуск:  python run_all.py --kit-dir sample_kit
Выход:   консольная таблица + autotests_report.json + report_autotests.md
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from checks import kit_check, material_check, revision_check, field_check, reconcile_check


def run_all(kit_dir: str):
    results = [
        kit_check.run(kit_dir),
        material_check.run(kit_dir),
        revision_check.run(kit_dir),
        field_check.run(kit_dir),
        reconcile_check.run(kit_dir),
    ]
    return results


def render_md(results):
    lines = ["# Отчёт автотестов", ""]
    total_pass = 0
    for r in results:
        mark = "PASS" if r["passed"] else "FAIL"
        total_pass += r["passed"]
        lines.append(f"## {r['check']} — {mark}")
        lines.append("")
        for i in r["issues"]:
            lines.append(f"- **{i['status']}** — {i['message']}")
        lines.append("")
    lines.insert(2, f"**Итог: {total_pass}/{len(results)} проверок пройдено**")
    lines.insert(3, "")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description="Автотесты сверки чертёж/ТЗ")
    ap.add_argument("--kit-dir", default="sample_kit")
    args = ap.parse_args()

    results = run_all(args.kit_dir)

    # Консольная таблица
    width = max((len(r["check"]) for r in results), default=20)
    print(f"{'Проверка':<{width}}  Статус   Проблем")
    print("-" * (width + 20))
    for r in results:
        print(f"{r['check']:<{width}}  {'PASS' if r['passed'] else 'FAIL':<8} {len(r['issues'])}")
        for i in r["issues"]:
            print(f"    [{i['severity']}] {i['status']}: {i['message']}")

    with open("autotests_report.json", "w", encoding="utf-8") as f:
        json.dump({"kit_dir": args.kit_dir, "results": results},
                  f, ensure_ascii=False, indent=2)
    with open("report_autotests.md", "w", encoding="utf-8") as f:
        f.write(render_md(results))
    print("\nJSON: autotests_report.json | Markdown: report_autotests.md")

    ok = all(r["passed"] for r in results)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()

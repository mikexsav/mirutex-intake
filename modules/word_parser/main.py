
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from word_parser import parse_docx


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Извлечение требований из технического задания Word (.docx)"
    )

    parser.add_argument(
        "--file",
        required=True,
        help="Путь к исходному DOCX",
    )

    parser.add_argument(
        "--part",
        help='Выбранная деталь, например "Вал 1"',
    )

    parser.add_argument(
        "--execution",
        help='Исполнение, например "00"',
    )

    parser.add_argument(
        "--output",
        default="report.json",
        help="Путь к JSON-отчёту",
    )

    args = parser.parse_args()

    try:
        result = parse_docx(
            args.file,
            args.part,
            args.execution,
        )

        output_path = Path(args.output)
        output_path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        output_path.write_text(
            json.dumps(
                result,
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

        summary = result["summary"]

        print("\n" + "=" * 45)
        print("           ПАРСИНГ ЗАВЕРШЁН")
        print("=" * 45)

        print(f"Файл: {args.file}")
        print(f"Деталь: {args.part or 'не выбрана'}")

        if args.execution:
            print(f"Исполнение: {args.execution}")

        print("\nРЕЗУЛЬТАТЫ:")
        print(f"Всего требований: {summary['total_requirements']}")
        print(f"  Индивидуальных: {summary['detail_requirements']}")
        print(f"  Общих: {summary['common_requirements']}")
        print(
            "  К другим деталям: "
            f"{summary['other_detail_requirements']}"
        )

        print("\nJSON-ОТЧЁТ:")
        print(output_path.resolve())

        if result["warnings"]:
            print("\nПРЕДУПРЕЖДЕНИЯ:")

            for warning in result["warnings"]:
                print(f"  - {warning}")

        print("=" * 45)

        return 0

    except Exception as exc:
        print(f"ОШИБКА: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

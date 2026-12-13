"""Combine document extracts and run the shared intake check."""

import argparse
import json
import re
import sys
from pathlib import Path

from check_intake import check_intake


JSON_BLOCK = re.compile(
    r"^[ \t]*```[ \t]*json[ \t]*\r?\n(.*?)^[ \t]*```[ \t]*(?:\r?\n|$)",
    re.IGNORECASE | re.MULTILINE | re.DOTALL,
)


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"В JSON повторяется ключ «{key[:80]}».")
        result[key] = value
    return result


def decode_json(content):
    def invalid_number(token):
        raise ValueError(f"Недопустимое число JSON: {token}")
    try:
        result = json.loads(content.removeprefix("\ufeff"), object_pairs_hook=unique_keys,
                            parse_constant=invalid_number)
    except RecursionError as error:
        raise ValueError("Слишком глубокая вложенность JSON.") from error

    # Enforce the same nesting limit under pytest, Gunicorn and the CLI.
    pending = [(result, 0)]
    while pending:
        item, depth = pending.pop()
        if isinstance(item, (list, dict)):
            if depth >= 64:
                raise ValueError("Слишком глубокая вложенность JSON.")
            children = item.values() if isinstance(item, dict) else item
            pending.extend((child, depth + 1) for child in children)
    return result


def parse_cowork_export(content):
    """Read a JSON export or one tagged JSON block in a copied chat reply."""
    try:
        return decode_json(content)
    except json.JSONDecodeError:
        blocks = JSON_BLOCK.findall(content)
        if not blocks and content.lstrip("\ufeff \t\r\n").startswith(("{", "[")):
            raise
        if len(blocks) != 1:
            raise ValueError(
                "В ответе GigaCowork ожидается JSON или ровно один блок ```json."
            ) from None
        return decode_json(blocks[0])


def team_evidence(packet, source):
    """Keep the drawing and request inputs tied to their declared source."""
    if not isinstance(packet, dict) or not isinstance(packet.get("evidence"), list):
        raise ValueError(f"Выписка {source} должна содержать массив evidence.")

    for index, entry in enumerate(packet["evidence"], start=1):
        if not isinstance(entry, dict) or entry.get("source") != source:
            raise ValueError(f"В записи {index} выписки {source} ожидается source={source}.")
    return packet["evidence"]


def assemble_team_report(drawing, request):
    """Run the intake check on two extracts in the agreed team format."""
    evidence = team_evidence(drawing, "drawing") + team_evidence(request, "request")
    return check_intake({"evidence": evidence})


def main():
    parser = argparse.ArgumentParser(description="Сборка выписок и входная проверка.")
    modes = parser.add_subparsers(dest="mode", required=True)
    cowork = modes.add_parser("cowork", help="Один экспорт или ответ GigaCowork.")
    cowork.add_argument("export", type=Path, help="Файл JSON или Markdown.")
    team = modes.add_parser("team", help="Две выписки от команды.")
    team.add_argument("drawing", type=Path, help="Файл JSON из чертежа.")
    team.add_argument("request", type=Path, help="Файл JSON из ТЗ или заказа.")
    args = parser.parse_args()

    try:
        if args.mode == "cowork":
            content = args.export.read_text(encoding="utf-8-sig")
            report = check_intake(parse_cowork_export(content))
        else:
            drawing = decode_json(args.drawing.read_text(encoding="utf-8-sig"))
            request = decode_json(args.request.read_text(encoding="utf-8-sig"))
            report = assemble_team_report(drawing, request)
    except (OSError, ValueError) as error:
        print(f"Ошибка сборки: {error}", file=sys.stderr)
        return 2

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

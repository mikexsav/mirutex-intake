"""Compare model evidence against each source independently."""
from document_extract import material_parts
from integrate_intake import parse_cowork_export
from check_intake import normalize
from review import build_report, comparison_value, SOURCE_LABELS, LABELS


def readings(report, local=False):
    result = {}
    names = {normalize(row["value"]) for row in report["fields"].get("detail", [])
             if row["source"] == "drawing" and row["value"]}
    for key, rows in report["fields"].items():
        for row in rows:
            value = row["value"]
            if local and key == "material" and value:
                material = material_parts(value)
                if material:
                    value, standard = material
                    if standard:
                        result.setdefault(("material_standard", row["source"]), set()).add(normalize(standard))
            normalized = comparison_value(key, value, row["source"], row["reference"], names)
            result.setdefault((key, row["source"]), set()).add(normalized)
    return result


def crosscheck(report, response):
    remote = build_report(parse_cowork_export(response))
    original = readings(report, local=True)
    model = readings(remote)
    differences = []
    for key, source in sorted(original.keys() | model.keys()):
        left = original.get((key, source), set())
        right = model.get((key, source), set())
        if left == right:
            continue
        def describe(values):
            return ", ".join(sorted(value or "не читается" for value in values)) or "нет выписки"
        differences.append({
            "field": key, "source": source,
            "question": f'{LABELS[key]} ({SOURCE_LABELS[source]}). Парсер — {describe(left)}, GigaCowork — {describe(right)}.',
        })
    report["cowork"] = {"differences": differences, "report": remote}
    if differences or remote["status"] == "blocked":
        report["status"] = "blocked"
        blocked = {item["key"] for item in report["criteria"] if item["blocking"]}
        for diff in differences:
            report["issues"].append({**diff, "type": "model_difference", "blocking": True})
            blocked.add(diff["field"])
        for issue in remote["issues"]:
            if issue["blocking"]:
                blocked.add(issue["field"])
                report["issues"].append({**issue, "question": "GigaCowork. " + issue["question"]})
        # A separate standard or revision may exist only in the model response.
        existing = {item["key"] for item in report["criteria"]}
        for key in sorted(blocked - existing):
            report["criteria"].append({
                "key": key, "label": LABELS[key], "state": "model_difference",
                "blocking": True, "evidence": [],
            })
            report["fields"][key] = []
        for item in report["criteria"]:
            if item["key"] in blocked and not item["blocking"]:
                item.update(state="model_difference", blocking=True)
        matched = sum(item["state"] == "matched" for item in report["criteria"])
        review = sum(not item["blocking"] and item["state"] != "matched" for item in report["criteria"])
        report["metrics"].update(blocking=len(blocked), matched=matched, review=review)
    return report

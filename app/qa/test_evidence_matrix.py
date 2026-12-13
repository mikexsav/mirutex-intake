"""Independent mutations of each engineering field in each source."""
import json

import pytest

from crosscheck import crosscheck
from review import build_report

VALUES = {
    "detail": ("Вал 1", "Вал 2"),
    "execution": ("00", "01"),
    "drawing_figure": ("1", "2"),
    "material": ("Сталь 45", "Сталь 40"),
    "material_standard": ("ГОСТ 1050-2013", "ГОСТ 1050-88"),
    "drawing_revision": ("Б", "В"),
    "part_designation": ("АБ.120", "АБ.121"),
}
SOURCES = ["drawing", "request"]


def packet():
    return {"evidence": [
        dict(field=key, source=source, value=values[0], reference=f"{source} / {key}")
        for key, values in VALUES.items() for source in SOURCES
    ]}


def mutate(data, key, source, action):
    rows = data["evidence"]
    row = next(r for r in rows if (r["field"], r["source"]) == (key, source))
    if action == "remove":
        rows.remove(row)
    elif action == "contradict":
        rows.append(dict(row, value=VALUES[key][1], reference="вторая строка"))
    else:
        row["value"] = None if action == "unreadable" else VALUES[key][1]


def assert_consistent(report):
    counts = report["metrics"]
    assert counts["matched"] + counts["blocking"] + counts["review"] == len(report["criteria"])
    assert counts["blocking"] == sum(c["blocking"] for c in report["criteria"])
    assert (report["status"] == "blocked") == bool(counts["blocking"])


@pytest.mark.parametrize("key", VALUES)
@pytest.mark.parametrize("source", SOURCES)
@pytest.mark.parametrize("action", ["remove", "unreadable", "contradict"])
def test_source_decision(key, source, action):
    data = packet()
    mutate(data, key, source, action)
    report = build_report(data)
    assert_consistent(report)
    target = next(c for c in report["criteria"] if c["key"] == key)
    required = key in ("detail", "execution") or key == "material" and source == "drawing"
    expected = {"remove": "missing" if required else "single_source",
                "contradict": "conflict", "unreadable": "unreadable"}[action]
    assert target["state"] == expected
    assert target["blocking"] == (required or action == "contradict" or
                                  action == "unreadable" and key == "material")
    assert report["metrics"]["matched"] == 6


@pytest.mark.parametrize("key", VALUES)
@pytest.mark.parametrize("source", SOURCES)
@pytest.mark.parametrize("action", ["remove", "replace", "unreadable"])
def test_model_difference_is_attributed_to_exact_source(key, source, action):
    data = packet()
    mutate(data, key, source, action)
    result = crosscheck(build_report(packet()), json.dumps(data))
    assert_consistent(result)
    assert result["metrics"]["blocking"] == 1
    assert [(d["field"], d["source"]) for d in result["cowork"]["differences"]] == [(key, source)]


@pytest.mark.parametrize("key", ["drawing_revision", "material_standard", "part_designation"])
@pytest.mark.parametrize("source", SOURCES)
def test_model_only_field_has_visible_blocking_row(key, source):
    data = packet()
    local = packet()
    for side in SOURCES:
        mutate(local, key, side, "remove")
    mutate(data, key, source, "remove")
    result = crosscheck(build_report(local), json.dumps(data))
    assert_consistent(result)
    assert result["fields"][key] == []
    assert [c["key"] for c in result["criteria"] if c["blocking"]] == [key]


@pytest.mark.parametrize("name,value", [
    ("reference", ""), ("reference", "  "), ("reference", 1), ("reference", "я"*1001),
    ("field", "part"), ("field", {}), ("field", None), ("source", "pdf"),
    ("source", ["drawing"]), ("source", None), ("value", False), ("value", 0),
    ("value", "   "), ("value", "я"*301), ("value", ["00"]), ("value", {}),
])
def test_invalid_row(name, value):
    data = packet()
    data["evidence"][0][name] = value
    with pytest.raises(ValueError):
        build_report(data)


@pytest.mark.parametrize("size", [119, 120, 121])
def test_evidence_limits(size):
    rows = [dict(packet()["evidence"][0], reference=str(i)) for i in range(size)]
    if size > 120:
        with pytest.raises(ValueError):
            build_report({"evidence": rows})
    else:
        assert build_report({"evidence": rows})["metrics"]["evidence"] == size


@pytest.mark.parametrize("name,blocked", [
    ("Вал 1", True), ("Вал 2", False), ("Корпус 1", False), ("Корпус 2", False),
    ("Вал 3", True),
])
def test_scope_without_explicit_execution(name, blocked):
    data = packet()
    for side in SOURCES:
        mutate(data, "execution", side, "remove")
    for row in data["evidence"]:
        if row["field"] == "detail":
            row["value"] = name
    result = build_report(data)
    assert (result["status"] == "blocked") == blocked
    assert_consistent(result)


@pytest.mark.parametrize("fragment", [
    "NaN", "Infinity", "-Infinity", "[" * 1200 + "]" * 1200,
    '{"value":"00","value":"01"}', '{"field":"detail","field":"execution"}',
])
def test_invalid_model_payload_rejected(fragment):
    with pytest.raises(ValueError):
        crosscheck(build_report(packet()), '{"evidence":[],"extra":' + fragment + '}')

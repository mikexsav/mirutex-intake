"""Expected results for the additional reconciliation scenarios."""

from dataclasses import dataclass


VAL1_MATERIAL = "Сталь 38Х2МЮА ГОСТ 4543-71"
VAL2_MATERIAL = "Сталь 38Х2МЮА ГОСТ 4543-2016"
HOUSING_MATERIAL = "ВЧ45 ГОСТ 7293-85"
OTHER_MATERIAL = "Сталь 45 ГОСТ 1050-2013"


@dataclass(frozen=True)
class FixtureEdit:
    original: str
    replacement: str


EDITS = {
    "figure_conflict": FixtureEdit(
        "исполнение 00 рис 1. Шлицевой конец вала.",
        "исполнение 01 рис 1. Шлицевой конец вала.",
    ),
    "material_normalized": FixtureEdit(
        "исполнение 00 рис 1. Шлицевой конец вала.",
        "исполнение 00 рис 1. Шлицевой конец вала. Материал:  сталь  38х2мюа  гост 4543-71.",
    ),
    "val2_wrong_standard": FixtureEdit(
        "<w:t>2</w:t></w:r></w:p>",
        "<w:t>2. Материал: сталь 38Х2МЮА ГОСТ 4543-71.</w:t></w:r></w:p>",
    ),
    "two_conflicts": FixtureEdit(
        "исполнение 00 рис 1. Шлицевой конец вала.",
        "исполнение 01 рис 1. Шлицевой конец вала. Материал: сталь 45 ГОСТ 1050-2013.",
    ),
}


@dataclass(frozen=True)
class Field:
    status: str
    pdf: str | int | None
    docx: str | int | None
    unreadable_source: str | None = None


@dataclass(frozen=True)
class Scenario:
    name: str
    part: str
    drawing: str
    spec: str
    status: str
    fields: dict[str, Field]


SCENARIOS = (
    Scenario("figure_conflict", "Вал 1", "drawing", "figure_conflict", "conflict", {
        "execution": Field("ok", "01", "01"),
        "figure": Field("conflict", 2, 1),
        "material": Field("source_only", VAL1_MATERIAL, None),
    }),
    Scenario("original_val2", "Вал 2", "val2", "original", "ok", {
        "part": Field("ok", "Вал 2", "Вал 2"),
        "material": Field("source_only", VAL2_MATERIAL, None),
    }),
    Scenario("original_housing1", "Корпус 1", "housing1", "original", "ok", {
        "part": Field("ok", "Корпус 1", "Корпус 1"),
        "material": Field("source_only", HOUSING_MATERIAL, None),
    }),
    Scenario("original_housing2", "Корпус 2", "housing2", "original", "ok", {
        "part": Field("ok", "Корпус 2", "Корпус 2"),
        "material": Field("source_only", HOUSING_MATERIAL, None),
    }),
    Scenario("different_housing_same_material", "Корпус 1", "housing2", "original", "conflict", {
        "part": Field("conflict", "Корпус 2", "Корпус 1"),
        "material": Field("source_only", HOUSING_MATERIAL, None),
    }),
    Scenario("material_normalized", "Вал 1", "drawing", "material_normalized", "ok", {
        "execution": Field("ok", "00", "00"),
        "figure": Field("ok", 1, 1),
        "material": Field("ok", VAL1_MATERIAL, VAL1_MATERIAL),
    }),
    Scenario("same_grade_different_standard", "Вал 2", "val2", "val2_wrong_standard", "conflict", {
        "part": Field("ok", "Вал 2", "Вал 2"),
        "material": Field("conflict", VAL2_MATERIAL, VAL1_MATERIAL),
    }),
    Scenario("two_conflicts", "Вал 1", "drawing", "two_conflicts", "conflict", {
        "execution": Field("ok", "01", "01"),
        "figure": Field("conflict", 2, 1),
        "material": Field("conflict", VAL1_MATERIAL, OTHER_MATERIAL),
    }),
    Scenario("readable_scan", "Вал 1", "scan_readable", "material_normalized", "ok", {
        "material": Field("ok", VAL1_MATERIAL, VAL1_MATERIAL),
    }),
    Scenario("unreadable_material_scan", "Вал 1", "scan_masked", "material_normalized", "unreadable", {
        "material": Field("unreadable", None, VAL1_MATERIAL, unreadable_source="pdf"),
    }),
)

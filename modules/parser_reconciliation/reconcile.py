"""
Модуль сверки результатов двух парсеров чертежа.

Вход: два словаря (JSON) в одной схеме, например
    парсер A — текстовый слой PDF (pdfplumber / regex),
    парсер B — vision-LLM (GigaChat и т.п.) по картинке чертежа.

Схема входа (все секции необязательные):
{
  "source": "pdf_text",
  "document": {                      # основная надпись
      "designation": "Вал 2", "name": "Вал",
      "material": "Сталь 38Х2МЮА ГОСТ 4543-2016",
      "mass_kg": 1.21, "scale": "2:1", "format": "A1", "sheets": 1, "litera": "А"
  },
  "dimensions": [                    # строка ИЛИ словарь
      "Ø35h8(-0,039)",
      {"type": "diameter", "nominal": 40, "fit": "k6", "upper": 0.018, "lower": 0.002}
  ],
  "roughness": ["Ra 3,2", {"param": "Ra", "value": 0.8}],
  "requirements": ["25...30 HRC", "Острые кромки притупить 0,2х45°"]
}

Что делает:
  1. Нормализует данные (запятые/точки, кириллица/латиница-двойники, Ø, ×, «кг» и т.д.).
  2. Сверяет поля основной надписи, размеры с допусками, шероховатости, ТТ.
  3. Каждому элементу ставит статус: MATCH / PARTIAL / CONFLICT / ONLY_A / ONLY_B / MISSING
     и важность: critical / major / minor / info.
  4. Строит объединённый результат (merged) и итоговый статус документа.

Запуск:  python reconcile.py parser_a.json parser_b.json [-o report.json]
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


# ───────────────────────────── статусы ─────────────────────────────

class Status(str, Enum):
    MATCH = "MATCH"        # совпадает
    PARTIAL = "PARTIAL"    # совпадает, но один источник дал меньше деталей / другая формулировка
    CONFLICT = "CONFLICT"  # значения противоречат друг другу
    ONLY_A = "ONLY_A"      # нашёл только парсер A (пропуск у B)
    ONLY_B = "ONLY_B"      # нашёл только парсер B (пропуск у A)
    MISSING = "MISSING"    # обязательное поле не нашёл никто


class Severity(str, Enum):
    CRITICAL = "critical"
    MAJOR = "major"
    MINOR = "minor"
    INFO = "info"


SEVERITY_ORDER = {Severity.CRITICAL: 0, Severity.MAJOR: 1, Severity.MINOR: 2, Severity.INFO: 3}


class Verdict(str, Enum):
    OK = "СОГЛАСОВАНО"
    OK_WITH_NOTES = "СОГЛАСОВАНО С ЗАМЕЧАНИЯМИ"
    NEEDS_REVIEW = "ТРЕБУЕТ ПРОВЕРКИ ИНЖЕНЕРОМ"
    CRITICAL = "КРИТИЧЕСКОЕ РАСХОЖДЕНИЕ"


@dataclass
class Finding:
    section: str               # document / dimensions / roughness / requirements
    key: str                   # что сравнивали
    status: Status
    severity: Severity
    value_a: Any = None
    value_b: Any = None
    merged: Any = None         # итоговое значение (None, если решать инженеру)
    message: str = ""

    def to_dict(self) -> dict:
        return {
            "section": self.section, "key": self.key,
            "status": self.status.value, "severity": self.severity.value,
            "value_a": self.value_a, "value_b": self.value_b,
            "merged": self.merged, "message": self.message,
        }


# ───────────────────────────── нормализация ─────────────────────────────

# латиница → кириллица (для канонического сравнения текста: 38X2MЮA == 38Х2МЮА)
_LAT2CYR = str.maketrans("ABCEHKMOPTXYaceopxy", "АВСЕНКМОРТХУасеорху")
# кириллица → латиница (для полей допусков: Н7 → H7, к6 → k6), регистр важен!
_CYR2LAT = str.maketrans("АВСЕНКМОРТХУаеорсухк", "ABCEHKMOPTXYaeopcyxk")


def canon_text(s: Any) -> str:
    """Канонический вид текста для сравнения."""
    if s is None:
        return ""
    s = unicodedata.normalize("NFKC", str(s))
    s = s.translate(_LAT2CYR).lower()
    s = s.replace("ё", "е")
    s = re.sub(r"[×*•x]", "х", s)            # знак умножения → кириллическая х
    s = re.sub(r"[−–—]", "-", s)
    s = re.sub(r"[ø⌀∅Ø]", "ø", s)
    s = re.sub(r"(\d),(\d)", r"\1.\2", s)    # 1,21 → 1.21
    s = s.replace("°", "")
    s = re.sub(r"\s+", " ", s).strip(" .;")
    return s


def to_number(v: Any) -> float | None:
    """'1,21 кг' → 1.21; None/мусор → None."""
    if v is None or v == "" or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    m = re.search(r"[-+]?\d+(?:[.,]\d+)?", str(v))
    return float(m.group().replace(",", ".")) if m else None


def num_equal(a: float | None, b: float | None, abs_tol=1e-6, rel_tol=0.0) -> bool:
    if a is None or b is None:
        return a is b
    return abs(a - b) <= max(abs_tol, rel_tol * max(abs(a), abs(b)))


def tokens_contained(short: str, long: str) -> bool:
    """Токены short идут подряд внутри long ('сталь 38х2мюа' ⊂ 'сталь 38х2мюа гост 4543-2016')."""
    s, l = short.split(), long.split()
    return bool(s) and any(l[i:i + len(s)] == s for i in range(len(l) - len(s) + 1))


# ───────────────────────────── основная надпись ─────────────────────────────

@dataclass
class FieldRule:
    kind: str                 # text | number
    critical: bool = False    # ошибка здесь = брак технологии
    required: bool = False    # должно быть найдено хотя бы одним парсером
    rel_tol: float = 0.0


DOC_FIELDS: dict[str, FieldRule] = {
    "designation": FieldRule("text", critical=True, required=True),
    "name":        FieldRule("text", required=True),
    "material":    FieldRule("text", critical=True, required=True),
    "mass_kg":     FieldRule("number", rel_tol=0.01),
    "scale":       FieldRule("text"),
    "format":      FieldRule("text"),
    "sheets":      FieldRule("number"),
    "litera":      FieldRule("text"),
}


def _empty(v: Any) -> bool:
    return v is None or (isinstance(v, str) and not v.strip())


def compare_document(a: dict, b: dict) -> list[Finding]:
    out: list[Finding] = []
    for name, rule in DOC_FIELDS.items():
        va, vb = a.get(name), b.get(name)
        f = Finding("document", name, Status.MATCH, Severity.INFO, va, vb)

        if _empty(va) and _empty(vb):
            if not rule.required:
                continue
            f.status, f.severity = Status.MISSING, Severity.CRITICAL
            f.message = "Обязательное поле не найдено ни одним парсером"
        elif _empty(va) or _empty(vb):
            f.status = Status.ONLY_A if _empty(vb) else Status.ONLY_B
            f.severity = Severity.MAJOR if rule.critical else Severity.MINOR
            f.merged = va if _empty(vb) else vb
            f.message = "Значение найдено только одним парсером — подтвердить по чертежу"
        elif rule.kind == "number":
            na, nb = to_number(va), to_number(vb)
            if na is not None and nb is not None and num_equal(na, nb, rel_tol=rule.rel_tol):
                f.merged = na
            else:
                f.status = Status.CONFLICT
                f.severity = Severity.CRITICAL if rule.critical else Severity.MAJOR
                f.message = f"Числа расходятся: {na} ≠ {nb}"
        else:
            ca, cb = canon_text(va), canon_text(vb)
            if ca == cb:
                f.merged = va
                if str(va).strip() != str(vb).strip():
                    f.message = "Совпало после нормализации (раскладка/запятые/пробелы)"
            elif name != "designation" and (tokens_contained(ca, cb) or tokens_contained(cb, ca)):
                f.status, f.merged = Status.PARTIAL, (va if len(ca) > len(cb) else vb)
                if rule.critical:
                    f.severity = Severity.MAJOR
                f.message = "Один источник дал более полное значение"
            elif not rule.critical and difflib.SequenceMatcher(None, ca, cb).ratio() >= 0.85:
                f.status, f.merged = Status.PARTIAL, va
                f.message = "Незначительное различие написания"
            else:
                f.status = Status.CONFLICT
                f.severity = Severity.CRITICAL if rule.critical else Severity.MAJOR
                f.message = "Значения противоречат друг другу"
        out.append(f)
    return out


# ───────────────────────────── размеры ─────────────────────────────

@dataclass
class Dim:
    type: str                        # diameter | linear | radius | thread | chamfer | angle | sphere
    nominal: float
    fit: str | None = None           # поле допуска / квалитет: h8, H7, k6, 6g
    upper: float | None = None       # верхнее отклонение
    lower: float | None = None       # нижнее отклонение
    pitch: float | None = None       # шаг резьбы
    angle: float | None = None       # угол фаски
    text: str = ""

    @property
    def toleranced(self) -> bool:
        return self.fit is not None or self.upper is not None or self.lower is not None

    def short(self) -> str:
        if self.text:
            return self.text
        p = {"diameter": "Ø", "radius": "R", "thread": "M", "sphere": "Сфера Ø"}.get(self.type, "")
        s = f"{p}{self.nominal:g}"
        if self.pitch:
            s += f"x{self.pitch:g}"
        if self.fit:
            s += ("-" if self.type == "thread" else "") + self.fit
        if self.upper is not None or self.lower is not None:
            s += f"({self.upper or 0:+g} {self.lower or 0:+g})"
        return s

    def to_dict(self) -> dict:
        d = {k: v for k, v in self.__dict__.items() if v not in (None, "")}
        d["text"] = self.short()
        return d


_NUM = r"\d+(?:\.\d+)?"


def _norm_fit(fit: str | None) -> str | None:
    if not fit:
        return None
    return unicodedata.normalize("NFKC", str(fit)).strip().translate(_CYR2LAT)


def parse_dimension_text(raw: str) -> Dim:
    """Разбор строки размера: 'Ø40k6(+0,018 +0,002)', 'M39х1,5-6g', '2х45°', '141,9-0,2', 'R1,6'."""
    s = unicodedata.normalize("NFKC", raw).strip()
    s = re.sub(r"(\d),(\d)", r"\1.\2", s)
    s = re.sub(r"[−–—]", "-", s)

    # резьба
    m = re.match(rf"^[MМ]\s*({_NUM})(?:\s*[xх×*]\s*({_NUM}))?(?:\s*-\s*(\d[A-Za-zА-Яа-я]{{1,2}}))?", s)
    if m:
        return Dim("thread", float(m[1]), fit=_norm_fit(m[3]),
                   pitch=float(m[2]) if m[2] else None, text=raw)
    # фаска
    m = re.match(rf"^({_NUM})\s*[xх×*•]\s*({_NUM})\s*°?$", s)
    if m:
        return Dim("chamfer", float(m[1]), angle=float(m[2]), text=raw)

    dtype, rest = "linear", s
    low = s.lower()
    if low.startswith("сфер"):
        dtype, rest = "sphere", re.sub(r"^сфер\w*\s*[ØøⲫΦ⌀∅]?", "", s, flags=re.I)
    elif s[:1] in "Øø⌀∅Φ":
        dtype, rest = "diameter", s[1:]
    elif s[:1] in "RrRр":
        dtype, rest = "radius", s[1:]
    rest = rest.strip()

    m = re.match(rf"^({_NUM})\s*(°)?\s*([A-Za-zА-Яа-я]{{1,2}}\d{{1,2}})?(.*)$", rest)
    if not m:
        raise ValueError(f"Не удалось разобрать размер: {raw!r}")
    nominal = float(m[1])
    if m[2]:
        dtype = "angle"
    fit = _norm_fit(m[3])
    upper = lower = None
    devs = re.findall(rf"([+\-±])\s*({_NUM})", m[4])
    if len(devs) == 1:
        sign, v = devs[0][0], float(devs[0][1])
        if sign == "±":
            upper, lower = v, -v
        elif sign == "+":
            upper, lower = v, 0.0
        else:
            upper, lower = 0.0, -v
    elif len(devs) >= 2:
        vals = [float(v) * (-1 if sg == "-" else 1) for sg, v in devs[:2]]
        upper, lower = max(vals), min(vals)
    return Dim(dtype, nominal, fit=fit, upper=upper, lower=lower, text=raw)


def to_dim(item: Any) -> Dim:
    if isinstance(item, str):
        return parse_dimension_text(item)
    d = parse_dimension_text(item["text"]) if item.get("text") and item.get("nominal") is None \
        else Dim(item.get("type", "linear"), float(to_number(item["nominal"])), text=item.get("text", ""))
    for k in ("type",):
        if item.get(k):
            setattr(d, k, item[k])
    if item.get("fit"):
        d.fit = _norm_fit(item["fit"])
    for k in ("upper", "lower", "pitch", "angle"):
        if item.get(k) is not None:
            setattr(d, k, to_number(item[k]))
    return d


_DIM_ATTRS = ("fit", "upper", "lower", "pitch", "angle")


def compare_dims(a: Dim, b: Dim) -> Finding:
    diffs, partial = [], []
    if not num_equal(a.nominal, b.nominal):
        diffs.append(f"номинал {a.nominal:g} ≠ {b.nominal:g}")
    for attr in _DIM_ATTRS:
        va, vb = getattr(a, attr), getattr(b, attr)
        if va is None and vb is None:
            continue
        if va is None or vb is None:
            partial.append(attr)
        elif (attr == "fit" and va != vb) or (attr != "fit" and not num_equal(va, vb)):
            diffs.append(f"{attr}: {va} ≠ {vb}")
    if a.type != b.type:
        partial.append("type")

    merged = Dim(a.type, a.nominal, text="")
    for attr in _DIM_ATTRS:
        setattr(merged, attr, getattr(a, attr) if getattr(a, attr) is not None else getattr(b, attr))
    if a.type == "linear" and b.type != "linear":
        merged.type = b.type

    key = a.short()
    if diffs:
        tol_conflict = any(not d.startswith("номинал") for d in diffs)
        sev = Severity.CRITICAL if (tol_conflict or a.type == "thread") else Severity.MAJOR
        return Finding("dimensions", key, Status.CONFLICT, sev, a.to_dict(), b.to_dict(),
                       None, "Расхождение: " + "; ".join(diffs))
    if partial:
        msg = "Один источник дал меньше данных: " + ", ".join(partial)
        sev = Severity.MINOR if "type" in partial else Severity.INFO
        return Finding("dimensions", key, Status.PARTIAL, sev, a.to_dict(), b.to_dict(),
                       merged.to_dict(), msg)
    return Finding("dimensions", key, Status.MATCH, Severity.INFO, a.to_dict(), b.to_dict(),
                   merged.to_dict())


def _pair_score(a: Dim, b: Dim) -> float:
    f = compare_dims(a, b)
    return {Status.MATCH: 3, Status.PARTIAL: 2, Status.CONFLICT: 1}.get(f.status, 0)


def compare_dimensions(list_a: list, list_b: list) -> list[Finding]:
    A = [to_dim(x) for x in list_a]
    B = [to_dim(x) for x in list_b]
    used_a, used_b = set(), set()
    out: list[Finding] = []

    def greedy(candidates):
        # candidates: (приоритет, ia, ib) — меньше = лучше
        for _, ia, ib in sorted(candidates):
            if ia in used_a or ib in used_b:
                continue
            used_a.add(ia); used_b.add(ib)
            out.append(compare_dims(A[ia], B[ib]))

    # проход 1: тот же тип и номинал (допуски сравниваются внутри)
    greedy([(-_pair_score(a, b), i, j) for i, a in enumerate(A) for j, b in enumerate(B)
            if a.type == b.type and num_equal(a.nominal, b.nominal)])
    # проход 2: тот же номинал, но разный тип (один парсер не увидел Ø и т.п.)
    greedy([(-_pair_score(a, b), i, j) for i, a in enumerate(A) for j, b in enumerate(B)
            if i not in used_a and j not in used_b and num_equal(a.nominal, b.nominal)])
    # проход 3: тот же тип, близкий номинал — вероятная ошибка распознавания цифры
    greedy([(abs(a.nominal - b.nominal), i, j) for i, a in enumerate(A) for j, b in enumerate(B)
            if i not in used_a and j not in used_b and a.type == b.type
            and abs(a.nominal - b.nominal) <= max(0.5, 0.02 * max(a.nominal, b.nominal))
            and (a.fit == b.fit or not (a.fit and b.fit))])

    for i, d in enumerate(A):
        if i not in used_a:
            out.append(Finding("dimensions", d.short(), Status.ONLY_A,
                               Severity.MAJOR if d.toleranced or d.type == "thread" else Severity.MINOR,
                               d.to_dict(), None, d.to_dict(), "Размер пропущен парсером B"))
    for j, d in enumerate(B):
        if j not in used_b:
            out.append(Finding("dimensions", d.short(), Status.ONLY_B,
                               Severity.MAJOR if d.toleranced or d.type == "thread" else Severity.MINOR,
                               None, d.to_dict(), d.to_dict(), "Размер пропущен парсером A"))
    return out


# ───────────────────────────── шероховатость ─────────────────────────────

def to_roughness(item: Any) -> tuple[str, float]:
    if isinstance(item, dict):
        return (str(item.get("param", "Ra")).strip().capitalize(), float(to_number(item["value"])))
    if isinstance(item, (int, float)):
        return ("Ra", float(item))
    s = str(item)
    m = re.match(r"\s*(R[az]|Rmax)?", s, re.I)
    param = (m[1] or "Ra").capitalize() if m else "Ra"
    return (param, float(to_number(s[m.end():] if m else s)))


def compare_roughness(list_a: list, list_b: list) -> list[Finding]:
    from collections import Counter
    ca = Counter(to_roughness(x) for x in list_a)
    cb = Counter(to_roughness(x) for x in list_b)
    out = []
    for key in sorted(set(ca) | set(cb), key=lambda k: (k[0], k[1])):
        na, nb = ca[key], cb[key]
        label = f"{key[0]} {key[1]:g}"
        if na == nb:
            st, msg = Status.MATCH, ""
        elif na > nb:
            st, msg = Status.ONLY_A, f"Вхождений: A={na}, B={nb}"
        else:
            st, msg = Status.ONLY_B, f"Вхождений: A={na}, B={nb}"
        out.append(Finding("roughness", label, st,
                           Severity.INFO if st == Status.MATCH else Severity.MINOR,
                           na, nb, max(na, nb), msg))
    return out


# ───────────────────────────── технические требования ─────────────────────────────

def _req_canon(s: str) -> str:
    return canon_text(re.sub(r"^\s*\d+\s*[.)](?!\d)\s*", "", str(s)))   # убрать нумерацию "3."


def _numbers(s: str) -> list[float]:
    return [float(x) for x in re.findall(r"[+-]?\d+(?:\.\d+)?", s)]


def compare_requirements(list_a: list, list_b: list) -> list[Finding]:
    A = [_req_canon(x) for x in list_a]
    B = [_req_canon(x) for x in list_b]
    pairs = sorted(((difflib.SequenceMatcher(None, a, b).ratio(), i, j)
                    for i, a in enumerate(A) for j, b in enumerate(B)), reverse=True)
    used_a, used_b, out = set(), set(), []
    for ratio, i, j in pairs:
        if ratio < 0.6 or i in used_a or j in used_b:
            continue
        used_a.add(i); used_b.add(j)
        key = str(list_a[i])[:60]
        if _numbers(A[i]) != _numbers(B[j]):
            out.append(Finding("requirements", key, Status.CONFLICT, Severity.MAJOR,
                               list_a[i], list_b[j], None,
                               f"Похожие требования, но разные числа: {_numbers(A[i])} ≠ {_numbers(B[j])}"))
        elif A[i] == B[j]:
            out.append(Finding("requirements", key, Status.MATCH, Severity.INFO,
                               list_a[i], list_b[j], list_a[i]))
        else:
            # Similarity identifies a pair, but cannot establish semantic equivalence.
            out.append(Finding("requirements", key, Status.PARTIAL, Severity.MAJOR,
                               list_a[i], list_b[j], None,
                               f"Формулировки отличаются (сходство {ratio:.0%}), числа совпадают"))
    for i, x in enumerate(list_a):
        if i not in used_a:
            out.append(Finding("requirements", str(x)[:60], Status.ONLY_A, Severity.MAJOR,
                               x, None, x, "Требование пропущено парсером B"))
    for j, x in enumerate(list_b):
        if j not in used_b:
            out.append(Finding("requirements", str(x)[:60], Status.ONLY_B, Severity.MAJOR,
                               None, x, x, "Требование пропущено парсером A"))
    return out


# ───────────────────────────── итог ─────────────────────────────

@dataclass
class ReconciliationResult:
    source_a: str
    source_b: str
    verdict: Verdict
    agreement: float                      # доля совпавших элементов, 0..1
    findings: list[Finding] = field(default_factory=list)

    @property
    def counts(self) -> dict:
        c = {s.value: 0 for s in Status}
        for f in self.findings:
            c[f.status.value] += 1
        return c

    @property
    def severity_counts(self) -> dict:
        c = {s.value: 0 for s in Severity}
        for f in self.findings:
            if f.status not in (Status.MATCH,):
                c[f.severity.value] += 1
        return c

    def merged(self) -> dict:
        """Сводные данные: согласованные значения + список вопросов к инженеру."""
        doc, dims, rough, reqs, unresolved = {}, [], [], [], []
        for f in self.findings:
            if f.merged is None and f.status != Status.MATCH:
                unresolved.append(f.to_dict())
                continue
            if f.section == "document":
                doc[f.key] = f.merged
            elif f.section == "dimensions":
                dims.append({**f.merged, "status": f.status.value})
            elif f.section == "roughness":
                rough.append({"value": f.key, "count": f.merged, "status": f.status.value})
            elif f.section == "requirements":
                reqs.append({"text": f.merged, "status": f.status.value})
        return {"document": doc, "dimensions": dims, "roughness": rough,
                "requirements": reqs, "unresolved": unresolved}

    def to_dict(self) -> dict:
        return {
            "source_a": self.source_a, "source_b": self.source_b,
            "verdict": self.verdict.value, "agreement": round(self.agreement, 3),
            "counts": self.counts, "severity_counts": self.severity_counts,
            "findings": [f.to_dict() for f in self.findings],
            "merged": self.merged(),
        }

    def report(self) -> str:
        lines = [
            f"ИТОГОВЫЙ СТАТУС: {self.verdict.value}",
            f"Источники: A = {self.source_a}, B = {self.source_b}",
            f"Согласованность: {self.agreement:.0%}  |  " +
            ", ".join(f"{k}: {v}" for k, v in self.counts.items() if v),
            f"Важность расхождений: " +
            ", ".join(f"{k}: {v}" for k, v in self.severity_counts.items() if v),
            "",
        ]
        issues = [f for f in self.findings if f.status != Status.MATCH]
        issues.sort(key=lambda f: (SEVERITY_ORDER[f.severity], f.section))
        if not issues:
            lines.append("Расхождений нет.")
        for f in issues:
            lines.append(f"[{f.severity.value.upper():8}] {f.status.value:8} {f.section}/{f.key}")
            if f.message:
                lines.append(f"           {f.message}")
            if f.status in (Status.CONFLICT, Status.PARTIAL):
                lines.append(f"           A: {_brief(f.value_a)}")
                lines.append(f"           B: {_brief(f.value_b)}")
        return "\n".join(lines)


def _brief(v: Any) -> str:
    if isinstance(v, dict):
        return v.get("text") or json.dumps(v, ensure_ascii=False)
    return str(v)


def decide_verdict(findings: list[Finding], agreement: float,
                   review_threshold: float = 0.7) -> Verdict:
    """Правила итогового статуса."""
    sev = {f.severity for f in findings if f.status != Status.MATCH}
    if Severity.CRITICAL in sev:
        return Verdict.CRITICAL
    if Severity.MAJOR in sev or agreement < review_threshold:
        return Verdict.NEEDS_REVIEW
    if Severity.MINOR in sev:
        return Verdict.OK_WITH_NOTES
    return Verdict.OK


def reconcile(a: dict, b: dict) -> ReconciliationResult:
    """Главная функция: сверить результаты двух парсеров."""
    findings: list[Finding] = []
    findings += compare_document(a.get("document") or {}, b.get("document") or {})
    findings += compare_dimensions(a.get("dimensions") or [], b.get("dimensions") or [])
    findings += compare_roughness(a.get("roughness") or [], b.get("roughness") or [])
    findings += compare_requirements(a.get("requirements") or [], b.get("requirements") or [])

    agreed = sum(f.status == Status.MATCH or (f.status == Status.PARTIAL and f.merged is not None) for f in findings)
    agreement = agreed / len(findings) if findings else 0.0
    verdict = decide_verdict(findings, agreement)
    return ReconciliationResult(a.get("source", "A"), b.get("source", "B"),
                                verdict, agreement, findings)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Сверка результатов двух парсеров чертежа")
    ap.add_argument("parser_a"); ap.add_argument("parser_b")
    ap.add_argument("-o", "--output", help="куда сохранить полный JSON-отчёт")
    args = ap.parse_args(argv)
    with open(args.parser_a, encoding="utf-8") as fa, open(args.parser_b, encoding="utf-8") as fb:
        res = reconcile(json.load(fa), json.load(fb))
    print(res.report())
    if args.output:
        with open(args.output, "w", encoding="utf-8") as fo:
            json.dump(res.to_dict(), fo, ensure_ascii=False, indent=2)
        print(f"\nJSON-отчёт: {args.output}")
    # код выхода удобен для конвейера: 0 — ок, 1 — нужна проверка, 2 — критично
    return {Verdict.OK: 0, Verdict.OK_WITH_NOTES: 0, Verdict.NEEDS_REVIEW: 1, Verdict.CRITICAL: 2}[res.verdict]


if __name__ == "__main__":
    sys.exit(main())

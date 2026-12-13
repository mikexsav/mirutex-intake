# -*- coding: utf-8 -*-
"""Единый контракт данных для всех проверок."""
from dataclasses import dataclass, field
from typing import Optional, List

# Порог уверенности OCR: ниже — поле считается нечитаемым.
# Меняется в одном месте (для демо можно поднять до 0.85 — статусы пересчитаются).
OCR_CONF_THRESHOLD = 0.6

# Статусы сверки
STATUS_OK = "OK"
STATUS_MISMATCH = "РАСХОЖДЕНИЕ"
STATUS_UNREADABLE = "НЕЧИТАЕМО"
STATUS_MISSING_KIT = "НЕТ В КОМПЛЕКТЕ"
STATUS_MISSING_TZ = "НЕТ В ТЗ"
STATUS_MISSING = "ПРОПУЩЕНО"


@dataclass
class Field:
    name: str
    value: Optional[str] = None         # None = значения нет вообще
    confidence: float = 1.0             # уверенность OCR/парсера
    drawing_zone: Optional[str] = None  # лист/зона на чертеже
    tz_point: Optional[str] = None      # пункт ТЗ


@dataclass
class PartData:
    name: str
    material: Optional[str] = None
    material_confidence: float = 1.0
    revision: str = "00"
    fields: List[Field] = field(default_factory=list)
    source: str = ""                    # откуда данные: "drawing" / "tz"


def is_readable(confidence: float) -> bool:
    return confidence >= OCR_CONF_THRESHOLD

# -*- coding: utf-8 -*-
"""Эталонные демо-данные (замены для вывода парсеров участников 1 и 2).

Когда парсеры готовы — подставляйте их JSON вместо этих словарей,
проверки менять не нужно.
"""

# Файлы, которые реально лежат в комплекте (sample_kit)
KIT_FILES = [
    "Вал_1_чертеж[1].pdf",
    "Вал 2 Чертеж.pdf",
    "Корпус 1.pdf",
    "Оборудование предприятия.pdf",
    "Перечень инструмента на складе.xlsx",
    "Тех. возможности завода на 31.01.2026 г..doc",
    "Техническое задание.docx",
]

# Состав комплекта по ТЗ (парсер Word, участник 2)
TZ_PARTS = {
    "Вал 1":    {"material": "38Х2МЮА", "tz_point": "п. 2.1"},
    "Вал 2":    {"material": "40Х",     "tz_point": "п. 3.4"},
    "Корпус 1": {"material": "СЧ20",    "tz_point": "п. 4.2", "revision": "02"},
    "Корпус 2": {"material": "СЧ15",    "tz_point": "п. 4.5"},
}

# Данные с чертежей (парсер PDF, участник 1)
DRAWINGS = {
    "Вал 1": {
        "material": "38Х2МЮА", "material_confidence": 0.95,
        "revision": "00",
        "fields": [
            {"name": "покрытие", "value": None, "confidence": 1.0,
             "drawing_zone": None, "tz_point": None},
            {"name": "шероховатость Ø50k6", "value": "Ra 0.8", "confidence": 0.55,
             "drawing_zone": None, "tz_point": None},
            {"name": "неуказанные предельные отклонения", "value": "H14", "confidence": 0.9,
             "drawing_zone": "зона D2", "tz_point": None},
        ],
    },
    "Вал 2": {
        "material": "Сталь 45", "material_confidence": 0.90,
        "revision": "00", "fields": [],
    },
    "Корпус 1": {
        "material": None, "material_confidence": 0.41,
        "revision": "00", "fields": [],
    },
}

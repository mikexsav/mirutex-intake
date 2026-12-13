from docx import Document
from word_parser.parser import parse_docx, _part_pattern


def make_docx(path):
    doc = Document()
    doc.add_paragraph("Цель:")
    doc.add_paragraph("Определить штучное (ТШТ) и подготовительно-заключительное время (ТПЗ) для каждой операции маршрута изготовления.")
    doc.add_paragraph("Чертеж Вал 1 – для расчета использовать исполнение 00 рис 1. Шлицевой конец вала.")
    doc.add_paragraph("Тип производства мелкосерийное. Коэффициент загрузки оборудования 0,75.")
    doc.add_paragraph("Необходимо определить тип заготовки.")
    doc.add_paragraph("Разработать предварительный маршрут изготовления деталей.")
    doc.add_paragraph("Определить оборудование, на котором будет изготавливаться деталь.")
    doc.add_paragraph("Рассчитать припуски на каждую обрабатываемую поверхность.")
    doc.add_paragraph("Выполнить подбор режущего инструмента.")
    doc.add_paragraph("Рассчитать режимы резания для каждого перехода.")
    doc.add_paragraph("Разработать окончательный маршрут изготовления детали.")
    doc.add_paragraph("Рассчитать техническую норму времени.")
    table = doc.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "Допуск"
    table.cell(0, 1).text = "Контролировать по чертежу"
    doc.save(path)


def test_exact_part_does_not_match_execution_suffix():
    assert _part_pattern("Вал 1").search("Чертеж Вал 1")
    assert not _part_pattern("Вал 1").search("Чертеж Вал 1-01")


def test_parser_extracts_common_and_specific(tmp_path):
    path = tmp_path / "tz.docx"
    make_docx(path)
    result = parse_docx(path, "Вал 1")
    assert result["selected_detail"]["execution"] == "00"
    assert result["summary"]["total_requirements"] >= 9
    assert result["summary"]["detail_requirements"] == 1
    assert result["summary"]["common_requirements"] >= 8
    specific = result["detail_requirements"][0]
    assert specific["source"]["type"] == "paragraph"
    assert specific["source"]["paragraph"] == 3
    assert specific["drawing_number"] == "1"


def test_table_source_is_preserved(tmp_path):
    path = tmp_path / "tz.docx"
    make_docx(path)
    result = parse_docx(path)
    table_reqs = [r for r in result["requirements"] if r["source"]["type"] == "table_cell"]
    assert table_reqs
    assert table_reqs[0]["source"]["table"] == 1


def test_unknown_part_raises(tmp_path):
    path = tmp_path / "tz.docx"
    make_docx(path)
    try:
        parse_docx(path, "Вал 3")
        assert False, "Ожидалась ошибка для отсутствующей детали"
    except ValueError as exc:
        assert "не найдена" in str(exc)


def test_missing_file_raises():
    try:
        parse_docx("no_such_file.docx")
        assert False
    except FileNotFoundError:
        pass


def test_non_docx_rejected(tmp_path):
    path = tmp_path / "bad.txt"
    path.write_text("test")
    try:
        parse_docx(path)
        assert False
    except ValueError as exc:
        assert ".docx" in str(exc)

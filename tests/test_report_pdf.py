"""Pruebas de los reportes PDF (base de datos, salud del código y colaboradores)."""
from services.report_builders import (
    build_code_health_report_html, build_contributors_report_html, build_database_report_html,
)
from services.report_pdf import esc, safe_diagram_html, safe_filename

HEALTH = {
    "dead_code": {"count": 1, "items": [{"name": "viejo", "file": "a/x.py", "line": 3,
                                          "kind": "función", "confidence": "alta"}], "note": "nota"},
    "duplicates": {"groups": 1, "duplicated_lines": 6, "window": 6, "items": [
        {"lines": 6, "snippet": "x = <b>1</b>",
         "occurrences": [{"file": "a.py", "start_line": 1, "end_line": 6},
                         {"file": "b.py", "start_line": 10, "end_line": 15}]}]},
    "heatmap": {"files": [{"file": "a.py", "loc": 10, "functions": 1, "total_complexity": 3,
                            "max_complexity": 3, "score": 80, "level": "crítico", "source": "ast"}],
                "total_files": 1, "summary": {"avg_score": 80, "hot_files": 1}},
    "summary": {"dead_code": 1, "duplicate_groups": 1, "duplicated_lines": 6, "hot_files": 1, "avg_heat": 80},
}


def test_salud_codigo_incluye_archivos_y_escapa_html():
    html = build_code_health_report_html({"name": "<script>x</script>"}, HEALTH, 70)
    assert "a/x.py" in html and "viejo" in html and "b.py" in html
    assert "<script>" not in html
    assert "&lt;b&gt;1&lt;/b&gt;" in html


def test_salud_codigo_sin_hallazgos():
    html = build_code_health_report_html({"name": "p"}, {}, 90)
    assert "No se detectó código muerto" in html and "No se detectó código duplicado" in html


def test_base_datos_usa_todas_las_fk_del_cliente():
    analysis = {"tables": ["pedidos"], "table_columns": {"pedidos": [{"name": "id", "type": "INT"}]},
                "foreign_keys": {"pedidos": {"column": "b_id", "references": "b", "ref_column": "id"}}}
    parsed = {"pedidos": {"columns": [{"name": "a_id", "type": "INT", "nullable": False},
                                      {"name": "b_id", "type": "INT", "nullable": True}],
                          "primaryKeys": [],
                          "foreignKeys": [{"column": "a_id", "references": {"table": "a", "column": "id"}},
                                          {"column": "b_id", "references": {"table": "b", "column": "id"}}]}}
    html = build_database_report_html(analysis, "t.sql", parsed)
    assert "FK → a.id" in html and "FK → b.id" in html and "Admite nulos" in html


def test_base_datos_sin_parsed_tables_usa_analisis():
    analysis = {"tables": ["t"], "table_columns": {"t": [{"name": "id", "type": "INT"}]},
                "table_primary_keys": {"t": ["id"]}}
    html = build_database_report_html(analysis)
    assert "Clave primaria:</strong> id" in html


def test_diagrama_descarta_urls_no_permitidas():
    assert safe_diagram_html('<img src="file:///etc/passwd">') == ""
    assert safe_diagram_html('<img src="http://interno/x.png">') == ""
    ok = safe_diagram_html('<img src="data:image/png;base64,AAAA" onerror="x()">')
    assert ok == '<img src="data:image/png;base64,AAAA" alt="Diagrama">'
    assert safe_diagram_html('<img src="https://www.planttext.com/plantuml/png/AbC_1">')


def test_colaboradores_porcentajes_y_vacio():
    people = [{"username": "ana", "commits": 75}, {"username": "luis", "commits": 25}]
    html = build_contributors_report_html({"name": "P"}, people, {"total_commits": 100, "unique_authors": 2}, [])
    assert "75.0 %" in html and "Principal" in html
    vacio = build_contributors_report_html({"name": "P"}, [], {}, [])
    assert "No hay colaboradores registrados" in vacio


def test_nombres_de_archivo_seguros():
    assert safe_filename("../a b", "x", "pdf").startswith("a_b_x_")
    assert esc("<&>") == "&lt;&amp;&gt;"

"""
services/report_builders.py

Construye el contenido de los reportes PDF de AutoDocs AI usando el diseño del
PDF de documentación técnica (ver services/report_pdf.py):

    build_database_report_html(analysis, filename=None)
    build_code_health_report_html(project, health, quality_score)
    build_contributors_report_html(project, contributors, stats, activities)

Son funciones puras (sin acceso a la base de datos ni a la red) para poder
probarlas fácilmente.
"""
from collections import defaultdict

from services.report_pdf import (
    bullet_list, empty, esc, fmt_date, level_badge, note, percent_bar, plural,
    render_report, safe_diagram_html, short_path, stat_grid, table,
)


def _int(value, default=0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _text_blocks(text: str) -> str:
    """Texto plano (posiblemente con viñetas '- ') → párrafos y listas escapados."""
    out, bullets = [], []

    def flush():
        if bullets:
            out.append(bullet_list(bullets))
            bullets.clear()

    for raw in str(text or '').splitlines():
        line = raw.strip()
        if not line:
            flush()
            continue
        if line[:2] in ('- ', '* ', '• '):
            bullets.append(line[2:].strip())
        else:
            flush()
            out.append(f'<p>{esc(line)}</p>')
    flush()
    return ''.join(out)


# ═════════════════════════════════════════════════════════════════════════════
#  1. Análisis de base de datos
# ═════════════════════════════════════════════════════════════════════════════
def _normalize_db_tables(analysis: dict, parsed_tables: dict = None) -> dict:
    """
    Unifica la estructura de cada tabla en
    ``{tabla: {"columns": [{name, type, nullable}], "pks": [..], "fks": [{column, table, ref_column}]}}``.

    Si el cliente envía ``parsed_tables`` (el análisis del SQL que ya hace el navegador, con
    ``nullable`` y todas las claves foráneas), se usa para cada tabla que traiga columnas.
    Si no, se usan los campos del análisis del servidor, que solo conserva una FK por tabla.
    """
    parsed_tables = parsed_tables if isinstance(parsed_tables, dict) else {}
    table_columns = analysis.get('table_columns') or {}
    primary_keys = analysis.get('table_primary_keys') or {}
    foreign_keys = analysis.get('foreign_keys') or {}
    names = list(analysis.get('tables') or [])
    for extra in parsed_tables:
        if extra not in names:
            names.append(extra)

    result = {}
    for name in names:
        src = parsed_tables.get(name)
        if isinstance(src, dict) and src.get('columns'):
            columns = [{'name': c.get('name', ''), 'type': c.get('type', ''), 'nullable': c.get('nullable')}
                       for c in src['columns'] if isinstance(c, dict)]
            pks = list(src.get('primaryKeys') or [])
            fks = []
            for fk in src.get('foreignKeys') or []:
                ref = fk.get('references') or {}
                fks.append({'column': fk.get('column', ''), 'table': ref.get('table', ''),
                            'ref_column': ref.get('column', '')})
        else:
            columns = [{'name': c.get('name', ''), 'type': c.get('type', ''), 'nullable': c.get('nullable')}
                       for c in (table_columns.get(name) or []) if isinstance(c, dict)]
            pks = list(primary_keys.get(name) or [])
            fks = []
            raw = foreign_keys.get(name)
            for fk in (raw if isinstance(raw, list) else ([raw] if raw else [])):
                if isinstance(fk, dict):
                    fks.append({'column': fk.get('column', ''), 'table': fk.get('references', ''),
                                'ref_column': fk.get('ref_column', '')})
        result[name] = {'columns': columns, 'pks': pks, 'fks': fks}
    return result


def build_database_report_html(analysis: dict, filename: str = None, parsed_tables: dict = None) -> str:
    analysis = analysis or {}
    stats = analysis.get('stats') or {}
    sources = analysis.get('data_sources') or {}
    warehouse = analysis.get('warehouse_schema') or {}

    structure = _normalize_db_tables(analysis, parsed_tables)
    tables = list(structure)
    total_tables = len(tables) or _int(stats.get('total_tables'))
    fk_count = sum(len(t['fks']) for t in structure.values())
    with_pk = sum(1 for t in structure.values() if t['pks'])
    total_columns = sum(len(t['columns']) for t in structure.values())
    schema_type = warehouse.get('type') or 'N/A'

    parts = []

    # Resumen
    parts.append('<h1>Resumen del análisis</h1>')
    parts.append(f'<p>{esc(analysis.get("summary") or "Análisis completado exitosamente.")}</p>')
    parts.append(stat_grid([
        (total_tables, 'Tablas'),
        (total_columns, 'Columnas'),
        (fk_count, 'Relaciones FK'),
        (f'{with_pk}/{total_tables}', 'Tablas con PK'),
        (max(total_tables - with_pk, 0), 'Tablas sin PK'),
        (schema_type, 'Esquema sugerido'),
    ]))

    # Diagrama E-R
    parts.append('<h1>Diagrama entidad-relación</h1>')
    er = safe_diagram_html(analysis.get('er_diagram'), 'Diagrama entidad-relación')
    parts.append(f'<div class="diagram">{er}</div>' if er else empty('No se pudo generar el diagrama E-R.'))

    # Estructura de tablas
    parts.append('<h1>Estructura de tablas</h1>')
    if not tables:
        parts.append(empty('No se encontraron tablas en el archivo analizado.'))
    for tname, info in structure.items():
        cols, pks = info['columns'], set(info['pks'])
        fk_by_col = {fk['column']: fk for fk in info['fks']}
        has_nullable = any(c.get('nullable') is not None for c in cols)
        block = [f'<h2>{esc(tname)}</h2>']
        if pks:
            block.append(f'<p><strong>Clave primaria:</strong> {esc(", ".join(sorted(pks)))}</p>')
        else:
            block.append('<p class="muted">Esta tabla no define clave primaria.</p>')
        if cols:
            rows = []
            for col in cols:
                cname = col['name']
                marks = []
                if cname in pks:
                    marks.append('PK')
                fk = fk_by_col.get(cname)
                if fk:
                    marks.append(f'FK → {fk["table"] or "?"}.{fk["ref_column"] or "?"}')
                row = [cname, col['type']]
                if has_nullable:
                    row.append('—' if col.get('nullable') is None else ('Sí' if col['nullable'] else 'No'))
                row.append(' · '.join(marks) or '—')
                rows.append(row)
            headers = ['Columna', 'Tipo'] + (['Admite nulos'] if has_nullable else []) + ['Clave']
            block.append(table(headers, rows))
        else:
            block.append(empty('No se detectaron columnas.'))
        parts.append('<div class="keep-block">' + ''.join(block) + '</div>' if len(cols) <= 14 else ''.join(block))

    # Relaciones
    parts.append('<h1>Relaciones (claves foráneas)</h1>')
    fk_rows = [[tname, fk['column'], fk['table'], fk['ref_column']]
               for tname, info in structure.items() for fk in info['fks']]
    if fk_rows:
        parts.append(table(['Tabla origen', 'Columna', 'Referencia a', 'Columna destino'], fk_rows))
    else:
        parts.append(empty('No se detectaron relaciones de clave foránea.'))

    # Fuentes y tipos de datos
    parts.append('<h1>Fuentes y tipos de datos</h1>')
    for key, label, empty_msg in (
        ('structured', 'Datos estructurados', 'No se detectaron tablas estructuradas.'),
        ('semi_structured', 'Datos semi-estructurados', 'No se detectaron campos semi-estructurados.'),
        ('unstructured', 'Datos no estructurados', 'No se detectaron datos no estructurados.'),
    ):
        items = sources.get(key) or []
        parts.append(f'<h2>{label} ({len(items)})</h2>')
        parts.append(bullet_list(items) if items else empty(empty_msg))

    # Preparación y minería
    parts.append('<h1>Preparación de datos</h1>')
    prep = analysis.get('data_preparation') or []
    parts.append(bullet_list(prep) if prep else empty('No se encontraron recomendaciones de preparación de datos.'))

    parts.append('<h1>Minería de datos</h1>')
    mining = analysis.get('data_mining_insights') or []
    parts.append(bullet_list(mining) if mining else empty('No se detectaron insights de minería de datos.'))

    # Data warehouse
    parts.append('<h1>Esquema de data warehouse</h1>')
    parts.append(f'<p><strong>Tipo:</strong> {esc(schema_type)}</p>')
    if warehouse.get('description'):
        parts.append(f'<p>{esc(warehouse["description"])}</p>')
    snow = safe_diagram_html(analysis.get('snowflake_diagram'), 'Esquema copo de nieve')
    parts.append(f'<div class="diagram">{snow}</div>' if snow
                 else empty('No se pudo generar un diagrama de esquema tipo copo de nieve.'))

    # IA y recomendaciones
    parts.append('<h1>Resumen con IA</h1>')
    ai = analysis.get('ai_summary')
    parts.append(_text_blocks(ai) if ai else empty(
        'No se generó resumen de IA. Configura GROQ_API_KEY en .env para habilitarlo.'))

    parts.append('<h1>Recomendaciones y observaciones</h1>')
    sugg = analysis.get('suggestions') or []
    parts.append(bullet_list(sugg) if sugg else empty('Sin observaciones adicionales.'))

    issued = fmt_date()
    return render_report(
        kicker='Documentación de base de datos',
        title=filename or 'Análisis de base de datos',
        subtitle='Estructura, relaciones y recomendaciones del esquema SQL',
        purpose=('Documento de referencia elaborado a partir del análisis del esquema SQL. '
                 'Consolida las tablas, columnas, claves y relaciones detectadas, junto con '
                 'recomendaciones para su preparación y explotación.'),
        meta=[
            ('Origen', filename or 'Archivo SQL'),
            ('Fecha de emisión', issued),
            ('Tablas', str(total_tables)),
            ('Columnas', str(total_columns)),
            ('Relaciones FK', str(fk_count)),
            ('Tablas con clave primaria', f'{with_pk} de {total_tables}'),
        ],
        sections_html=''.join(parts),
        header_label='DOCUMENTACIÓN DE BASE DE DATOS',
        footer_label='Uso técnico · Confidencial',
        control_text=(f'Origen: {filename or "archivo SQL"}. Fecha de emisión: {issued}. '
                      f'Alcance: {total_tables} tablas, {total_columns} columnas y {fk_count} relaciones.'),
    )


# ═════════════════════════════════════════════════════════════════════════════
#  2. Salud del código (Insights)
# ═════════════════════════════════════════════════════════════════════════════
HEAT_LEVELS = (('crítico', '75–100'), ('alto', '50–74'), ('medio', '25–49'), ('bajo', '0–24'))
MAX_PDF_HEAT_ROWS = 40
MAX_NAMES_PER_FILE = 6


def _dead_by_file(items):
    grouped = defaultdict(list)
    for it in items:
        grouped[it.get('file', '')].append(it)
    return sorted(grouped.items(), key=lambda kv: (-len(kv[1]), kv[0]))


def _dup_by_file(groups):
    stats = defaultdict(lambda: [0, 0])      # archivo -> [bloques, líneas]
    for g in groups:
        for occ in g.get('occurrences', []):
            start, end = _int(occ.get('start_line')), _int(occ.get('end_line'))
            stats[occ.get('file', '')][0] += 1
            stats[occ.get('file', '')][1] += max(end - start + 1, 0)
    return sorted(stats.items(), key=lambda kv: (-kv[1][1], kv[0]))


def _health_assessment(quality_score, dead, dup_groups, dup_lines, hot):
    issues = []
    if dead:
        issues.append(f'{plural(dead, "función sin uso", "funciones sin uso")} (código muerto)')
    if dup_groups:
        issues.append(f'{plural(dup_groups, "bloque duplicado", "bloques duplicados")} '
                      f'({dup_lines} líneas repetidas)')
    if hot:
        issues.append(f'{plural(hot, "archivo de complejidad alta o crítica", "archivos de complejidad alta o crítica")}')
    if not issues:
        return ('No se detectó código muerto, duplicado ni archivos de complejidad alta con los criterios '
                'del análisis. El código se encuentra en buen estado en estos tres aspectos.')
    return ('El análisis encontró ' + '; '.join(issues) + '. '
            f'El score de calidad general del proyecto es {quality_score}/100. '
            'Las secciones siguientes identifican los archivos concretos para priorizar la limpieza.')


def build_code_health_report_html(project: dict, health: dict, quality_score=0) -> str:
    project = project or {}
    health = health or {}
    name = str(project.get('name') or 'Proyecto')
    dead = health.get('dead_code') or {}
    dead_items = dead.get('items') or []
    dups = health.get('duplicates') or {}
    dup_groups = dups.get('items') or []
    heat = health.get('heatmap') or {}
    heat_files = heat.get('files') or []
    summary = health.get('summary') or {}

    dead_count = _int(dead.get('count'), len(dead_items))
    group_count = _int(dups.get('groups'), len(dup_groups))
    dup_lines = _int(dups.get('duplicated_lines'))
    hot_files = _int(summary.get('hot_files'), _int((heat.get('summary') or {}).get('hot_files')))
    avg_heat = summary.get('avg_heat', (heat.get('summary') or {}).get('avg_score', 0))
    total_files = _int(heat.get('total_files'), len(heat_files))
    window = _int(dups.get('window'), 6)

    parts = []

    # Resumen ejecutivo
    parts.append('<h1>Resumen ejecutivo</h1>')
    parts.append(f'<p>{esc(_health_assessment(quality_score, dead_count, group_count, dup_lines, hot_files))}</p>')
    parts.append(stat_grid([
        (f'{quality_score}/100', 'Score de calidad'),
        (dead_count, 'Código muerto'),
        (group_count, 'Bloques duplicados'),
        (dup_lines, 'Líneas duplicadas'),
        (hot_files, 'Archivos riesgo alto/crítico'),
        (avg_heat, 'Complejidad promedio (0-100)'),
    ]))

    # Código muerto
    parts.append('<h1>Código muerto</h1>')
    parts.append('<p>Funciones y métodos definidos cuyo nombre no aparece en ningún otro lugar del proyecto. '
                 'Son candidatos a eliminarse tras confirmar que no se invocan de forma dinámica.</p>')
    if not dead_items:
        parts.append(empty('No se detectó código muerto.'))
    else:
        parts.append('<h2>Archivos con código muerto</h2>')
        rows = []
        for file, items in _dead_by_file(dead_items):
            names = [i.get('name', '') for i in items]
            shown = ', '.join(names[:MAX_NAMES_PER_FILE])
            if len(names) > MAX_NAMES_PER_FILE:
                shown += f' … (+{len(names) - MAX_NAMES_PER_FILE})'
            rows.append([file, len(items), shown])
        parts.append(table(['Archivo', 'Elementos', 'Funciones / métodos sin uso'], rows, numeric_cols=(1,)))

        parts.append('<h2>Detalle por elemento</h2>')
        rows = [[f'{i.get("file", "")}:{i.get("line", 0)}', i.get('name', ''), i.get('kind', ''),
                 i.get('confidence', '')] for i in dead_items]
        parts.append(table(['Ubicación', 'Nombre', 'Tipo', 'Confianza'], rows))
        if dead.get('truncated'):
            parts.append(note(f'Se muestran los primeros {len(dead_items)} de {dead_count} elementos detectados.'))
    if dead.get('note'):
        parts.append(note(dead['note']))

    # Código duplicado
    parts.append('<h1>Código duplicado</h1>')
    parts.append(f'<p>Bloques de al menos {window} líneas significativas consecutivas que se repiten, sin importar '
                 'espacios ni sangría, en uno o varios archivos. Duplicar lógica aumenta el costo de mantenimiento '
                 'porque cada corrección debe aplicarse en todas las copias.</p>')
    if not dup_groups:
        parts.append(empty('No se detectó código duplicado.'))
    else:
        parts.append('<h2>Archivos con más duplicación</h2>')
        rows = [[file, blocks, lines] for file, (blocks, lines) in _dup_by_file(dup_groups)]
        parts.append(table(['Archivo', 'Bloques', 'Líneas duplicadas'], rows, numeric_cols=(1, 2)))

        parts.append('<h2>Grupos de bloques duplicados</h2>')
        for idx, group in enumerate(dup_groups, start=1):
            occs = group.get('occurrences', [])
            block = [f'<h3>Grupo {idx} · {_int(group.get("lines"))} líneas en {len(occs)} ubicaciones</h3>']
            block.append(table(
                ['Archivo', 'Desde la línea', 'Hasta la línea'],
                [[o.get('file', ''), o.get('start_line', ''), o.get('end_line', '')] for o in occs],
                numeric_cols=(1, 2),
            ))
            if group.get('snippet'):
                block.append(f'<pre><code>{esc(group["snippet"])}</code></pre>')
            parts.append('<div class="keep-block">' + ''.join(block) + '</div>')

    # Mapa de calor
    parts.append('<h1>Mapa de calor de complejidad</h1>')
    parts.append('<p>Puntaje de riesgo de 0 a 100 por archivo (sin contar archivos de prueba). Combina la '
                 'complejidad total, la complejidad de la función más compleja y el tamaño del archivo.</p>')
    if not heat_files:
        parts.append(empty('No hay datos de complejidad para mostrar.'))
    else:
        counts = defaultdict(int)
        for f in heat_files:
            counts[f.get('level', '')] += 1
        parts.append('<h2>Distribución por nivel de riesgo</h2>')
        parts.append(table(
            ['Nivel', 'Rango', 'Archivos'],
            [[level_badge(lvl), rng, counts.get(lvl, 0)] for lvl, rng in HEAT_LEVELS],
            numeric_cols=(2,), raw_cols=(0,),
        ))
        shown = heat_files[:MAX_PDF_HEAT_ROWS]
        parts.append(f'<h2>Archivos de mayor riesgo ({len(shown)} de {total_files})</h2>')
        rows = []
        for f in shown:
            max_cx = f.get('max_complexity')
            rows.append([f.get('file', ''), f.get('loc', 0), f.get('functions', 0), f.get('total_complexity', 0),
                         '—' if max_cx is None else max_cx, f.get('score', 0), level_badge(f.get('level', ''))])
        parts.append(table(['Archivo', 'Líneas', 'Funciones', 'Complej. total', 'Complej. máx.', 'Puntaje', 'Nivel'],
                           rows, numeric_cols=(1, 2, 3, 4, 5), raw_cols=(6,)))
        if any(f.get('source') == 'estimado' for f in shown):
            parts.append(note('En lenguajes distintos de Python la complejidad se estima a partir de las '
                              'ramas de control (if, for, while, switch…), por lo que es aproximada.'))

    # Acciones recomendadas
    parts.append('<h1>Acciones recomendadas</h1>')
    actions = []
    critical = [f for f in heat_files if f.get('level') in ('crítico', 'alto')]
    if critical:
        top = ', '.join(short_path(f.get('file', '')) for f in critical[:3])
        actions.append(f'Dividir o simplificar los archivos de mayor complejidad, empezando por: {top}.')
    high_conf = [i for i in dead_items if i.get('confidence') == 'alta']
    if high_conf:
        actions.append(f'Revisar y eliminar las {len(high_conf)} funciones sin uso de confianza alta '
                       f'({len({i.get("file") for i in high_conf})} archivos), verificando antes que no se '
                       'invoquen por reflexión o desde código externo.')
    if dup_groups:
        biggest = max(dup_groups, key=lambda g: _int(g.get('lines')) * len(g.get('occurrences', [])))
        files = ', '.join(short_path(o.get('file', '')) for o in biggest.get('occurrences', [])[:3])
        actions.append(f'Extraer a una función o módulo común el bloque duplicado de mayor impacto '
                       f'({_int(biggest.get("lines"))} líneas) presente en: {files}.')
    if not actions:
        actions.append('No hay acciones prioritarias: mantén el análisis actualizado con cada cambio importante.')
    parts.append(bullet_list(actions))

    issued = fmt_date()
    return render_report(
        kicker='Reporte de salud del código',
        title=name,
        subtitle='Código muerto, código duplicado y mapa de calor de complejidad',
        purpose=('Documento de apoyo para el mantenimiento del proyecto. Identifica los archivos con código '
                 'sin uso, lógica repetida y complejidad elevada, para priorizar tareas de limpieza y refactorización.'),
        meta=[
            ('Proyecto', name),
            ('Fecha de emisión', issued),
            ('Score de calidad', f'{quality_score}/100'),
            ('Archivos evaluados', str(total_files)),
            ('Código muerto', plural(dead_count, 'elemento')),
            ('Duplicación', f'{group_count} bloques · {dup_lines} líneas'),
        ],
        sections_html=''.join(parts),
        header_label='SALUD DEL CÓDIGO',
        footer_label='Uso técnico · Equipo de ingeniería',
        control_text=(f'Proyecto: {name}. Fecha de emisión: {issued}. Alcance: {total_files} archivos evaluados, '
                      f'{dead_count} elementos sin uso, {group_count} bloques duplicados.'),
    )


# ═════════════════════════════════════════════════════════════════════════════
#  3. Colaboradores
# ═════════════════════════════════════════════════════════════════════════════
def _participation(pct: float) -> str:
    if pct >= 40:
        return 'Principal'
    if pct >= 10:
        return 'Regular'
    return 'Ocasional'


def _bus_factor(commits_sorted, total) -> int:
    """Número mínimo de personas que concentran al menos el 50 % de los commits."""
    if total <= 0:
        return 0
    acc = 0
    for n, c in enumerate(commits_sorted, start=1):
        acc += c
        if acc * 2 >= total:
            return n
    return len(commits_sorted)


def build_contributors_report_html(project: dict, contributors: list, stats: dict = None,
                                   activities: list = None) -> str:
    project = project or {}
    stats = stats or {}
    activities = activities or []
    name = str(project.get('name') or 'Proyecto')
    repo_url = project.get('github_url') or ''

    people = sorted(
        [c for c in (contributors or []) if isinstance(c, dict)],
        key=lambda c: -_int(c.get('commits')),
    )
    commits_list = [_int(c.get('commits')) for c in people]
    total_commits = _int(stats.get('total_commits')) or sum(commits_list)
    unique = _int(stats.get('unique_authors')) or len(people)
    denom = sum(commits_list) or total_commits or 1

    parts = []
    parts.append('<h1>Resumen del equipo</h1>')
    if not people:
        parts.append(empty('No hay colaboradores registrados para este proyecto. Los colaboradores se obtienen '
                           'del historial de GitHub; verifica que el proyecto tenga una URL de repositorio asociada.'))
    else:
        mvp = people[0]
        mvp_pct = commits_list[0] / denom * 100
        top3_pct = sum(commits_list[:3]) / denom * 100
        bus = _bus_factor(commits_list, sum(commits_list))
        parts.append(f'<p>{esc(name)} cuenta con {plural(unique, "colaborador", "colaboradores")} y '
                     f'{plural(total_commits, "commit", "commits")} registrados. La persona con más aportaciones es '
                     f'<strong>{esc(mvp.get("username") or mvp.get("name"))}</strong> con '
                     f'{plural(commits_list[0], "commit", "commits")} ({mvp_pct:.1f} % del total).</p>')
        parts.append(stat_grid([
            (unique, 'Colaboradores'),
            (total_commits, 'Commits totales'),
            (f'{mvp_pct:.0f} %', 'Aporte del principal'),
            (f'{top3_pct:.0f} %', 'Aporte del top 3'),
            (bus, 'Factor de bus'),
            (len(activities), 'Eventos recientes'),
        ]))

        parts.append('<h1>Quiénes trabajan en el proyecto</h1>')
        rows = []
        for pos, (c, n) in enumerate(zip(people, commits_list), start=1):
            pct = n / denom * 100
            rows.append([
                pos,
                c.get('username') or c.get('name') or '—',
                n,
                f'{pct:.1f} %',
                percent_bar(pct),
                _participation(pct),
                c.get('role') or 'contributor',
            ])
        parts.append(table(['#', 'Colaborador', 'Commits', '% aporte', 'Distribución', 'Participación', 'Rol'],
                            rows, numeric_cols=(0, 2, 3), raw_cols=(4,)))

        parts.append('<h1>Distribución del trabajo</h1>')
        obs = []
        if len(people) == 1:
            obs.append('Todo el historial depende de una sola persona: el conocimiento del proyecto no está compartido.')
        else:
            if mvp_pct >= 60:
                obs.append(f'Una sola persona concentra el {mvp_pct:.0f} % de los commits. Conviene repartir '
                           'tareas y revisiones de código para reducir la dependencia.')
            obs.append(f'El 50 % de los commits lo aportan {plural(bus, "persona", "personas")} '
                       f'(factor de bus = {bus}). Un valor bajo indica riesgo si alguien deja el proyecto.')
            occasional = [c for c, n in zip(people, commits_list) if n / denom * 100 < 10]
            if occasional:
                obs.append(f'{plural(len(occasional), "colaborador", "colaboradores")} con participación ocasional '
                           '(menos del 10 % de los commits).')
        parts.append(bullet_list(obs))
        parts.append(note('Participación: Principal ≥ 40 % de los commits, Regular entre 10 % y 40 %, '
                          'Ocasional < 10 %. Los commits provienen del historial de GitHub del repositorio.'))

    # Actividad reciente
    parts.append('<h1>Actividad reciente</h1>')
    if not activities:
        parts.append(empty('Aún no hay actividad registrada. Configura el webhook de GitHub para registrar '
                           'commits y ramas en Insights.'))
    else:
        rows = []
        for a in activities[:40]:
            when = str(a.get('occurred_at') or a.get('received_at') or '')[:16].replace('T', ' ')
            kind = 'Rama creada' if a.get('kind') == 'branch' else 'Commit'
            rows.append([when, kind, a.get('branch', ''), a.get('author', '') or '—',
                         (a.get('message') or '')[:140]])
        parts.append(table(['Fecha', 'Tipo', 'Rama', 'Autor', 'Mensaje'], rows))
        if len(activities) > 40:
            parts.append(note(f'Se muestran los 40 eventos más recientes de {len(activities)}.'))

    issued = fmt_date()
    return render_report(
        kicker='Reporte de colaboradores',
        title=name,
        subtitle='Equipo, aportaciones y actividad del repositorio',
        purpose=('Documento de seguimiento del equipo. Identifica quiénes participan en el proyecto, cuánto '
                 'aporta cada persona y cómo se distribuye el trabajo, a partir del historial de GitHub.'),
        meta=[
            ('Proyecto', name),
            ('Fecha de emisión', issued),
            ('Colaboradores', str(unique)),
            ('Commits totales', str(total_commits)),
            ('Repositorio', repo_url or 'No asociado'),
            ('Fuente de datos', 'API de GitHub'),
        ],
        sections_html=''.join(parts),
        header_label='REPORTE DE COLABORADORES',
        footer_label='Uso interno · Equipo de ingeniería',
        control_text=(f'Proyecto: {name}. Fecha de emisión: {issued}. Alcance: {unique} colaboradores y '
                      f'{total_commits} commits.'),
    )

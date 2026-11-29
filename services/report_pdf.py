"""
services/report_pdf.py

Diseño compartido de los reportes PDF de AutoDocs AI.

Reproduce el diseño del PDF de documentación técnica (``DocumentExporter.to_html``):
portada con franja azul marino, índice con números de página, encabezados en
Arial, tablas con cabecera azul marino y bloque de control del documento. Lo usan:

* el reporte de análisis de base de datos (routes/analysis.py),
* el reporte de salud del código de Insights (routes/insights.py),
* el reporte de colaboradores (routes/projects.py).

El HTML se convierte a PDF con WeasyPrint. Si no está disponible (por ejemplo en
Windows sin las DLL de GTK) ``render_pdf_or_html`` devuelve el HTML, igual que el
exportador técnico cuando no puede generar el PDF.

Todo texto que viene de datos del usuario (nombres de tablas, rutas, mensajes de
commit, usuarios de GitHub) se escapa con ``esc``; solo los fragmentos que genera
la propia aplicación (diagramas) se insertan sin escapar vía ``raw``.
"""
import html as _html
import re
from datetime import datetime

_MONTHS_ES = (
    '', 'enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio',
    'julio', 'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre',
)

# Niveles de severidad → (fondo, texto). Paleta sobria, coherente con el PDF técnico.
LEVEL_COLORS = {
    'critico': ('#fde2e2', '#8a1c1c'),
    'alto': ('#fdecd2', '#8a4b0f'),
    'medio': ('#fdf6d0', '#7a5f0a'),
    'bajo': ('#dff3e4', '#1d5e34'),
}

REPORT_CSS = """
  *, *::before, *::after { box-sizing: border-box; }
  :root {
    --ink: #1f2937; --ink-soft: #475569; --navy: #17365d; --blue: #2f5597;
    --blue-soft: #dbe7f5; --paper: #ffffff; --panel: #f4f7fb; --rule: #b8c5d6;
    --muted: #64748b;
  }
  @page {
    size: A4 portrait;
    margin: 2.35cm 2.15cm 2.2cm 2.15cm;
    @top-left { content: "__HEADER__"; color: #52657a; font-family: "Arial", sans-serif; font-size: 7.5pt; font-weight: 700; letter-spacing: .08em; }
    @top-right { content: "__TITLE__"; color: #52657a; font-family: "Arial", sans-serif; font-size: 7.5pt; }
    @bottom-left { content: "__FOOTER__"; color: #718096; font-family: "Arial", sans-serif; font-size: 7.5pt; }
    @bottom-right { content: "Página " counter(page) " de " counter(pages); color: #52657a; font-family: "Arial", sans-serif; font-size: 8pt; }
  }
  @page cover { margin: 0; @top-left { content: none; } @top-right { content: none; } @bottom-left { content: none; } @bottom-right { content: none; } }
  @page contents { @top-left { content: "ÍNDICE"; } }

  html { font-size: 10.6pt; }
  body { margin: 0; background: var(--paper); color: var(--ink); font-family: "Liberation Serif", "Times New Roman", serif; line-height: 1.55; text-rendering: optimizeLegibility; }
  .cover { page: cover; height: 297mm; padding: 31mm 25mm 24mm; display: flex; flex-direction: column; background: #fff; border-top: 11mm solid var(--navy); border-bottom: 4mm solid var(--navy); }
  .cover-kicker { color: var(--blue); font-family: "Arial", sans-serif; font-size: 10pt; font-weight: 700; letter-spacing: .18em; text-transform: uppercase; margin-top: 9mm; }
  .cover h1 { border: 0; color: var(--navy); font-family: "Arial", sans-serif; font-size: 29pt; font-weight: 700; line-height: 1.14; margin: 20mm 0 5mm; padding: 0; overflow-wrap: anywhere; }
  .cover-subtitle { color: var(--ink-soft); font-family: "Arial", sans-serif; font-size: 14pt; line-height: 1.35; margin: 0; text-align: left; }
  .cover-rule { width: 31mm; border-top: 1.2mm solid var(--blue); margin: 12mm 0 0; }
  .cover-purpose { max-width: 135mm; color: #465569; font-size: 11pt; line-height: 1.55; margin-top: 10mm; text-align: left; }
  .cover-spacer { flex: 1; }
  .cover-meta { border-top: 1px solid var(--rule); border-bottom: 1px solid var(--rule); display: grid; grid-template-columns: 1fr 1fr; gap: 0; padding: 4mm 0; font-family: "Arial", sans-serif; font-size: 9pt; }
  .cover-meta div { padding: 2.1mm 4mm 2.1mm 0; overflow-wrap: anywhere; }
  .cover-meta strong { display: block; color: var(--navy); font-size: 7.5pt; letter-spacing: .07em; text-transform: uppercase; }
  .cover-footer { color: var(--muted); font-family: "Arial", sans-serif; font-size: 8pt; margin-top: 7mm; }

  .toc { page: contents; break-after: page; }
  .toc-title { color: var(--navy); font-family: "Arial", sans-serif; font-size: 21pt; border-bottom: 1.2mm solid var(--blue); padding-bottom: 3mm; margin: 0 0 10mm; }
  .toc-intro { color: var(--ink-soft); font-size: 9.7pt; margin: 0 0 6mm; text-align: left; }
  .toc-list { list-style: none; margin: 0; padding: 0; }
  .toc-list li { margin: 0; padding: 1.25mm 0; break-inside: avoid; }
  .toc-list a { color: var(--ink); display: block; text-decoration: none; }
  .toc-list a::after { content: leader('.') target-counter(attr(href), page); color: var(--muted); }
  .toc-list a span { background: #fff; padding-right: 1.5mm; }
  .toc-h1 { border-top: 1px solid #dbe3ed; font-family: "Arial", sans-serif; font-size: 10pt; font-weight: 700; margin-top: 2.2mm !important; }
  .toc-h2 { font-size: 9.2pt; padding-left: 6mm !important; }
  .toc-h3 { color: var(--ink-soft); font-size: 8.5pt; padding-left: 12mm !important; }

  h1, h2, h3, h4 { color: var(--navy); font-family: "Arial", sans-serif; text-align: left; break-after: avoid-page; page-break-after: avoid; break-inside: avoid; }
  h1 { font-size: 20pt; line-height: 1.2; border-bottom: 1.2mm solid var(--blue); margin: 12mm 0 6mm; padding: 0 0 3mm; }
  h1:first-child { margin-top: 0; }
  h2 { font-size: 15.5pt; line-height: 1.25; border-bottom: .35mm solid var(--rule); margin: 9mm 0 4mm; padding-bottom: 1.8mm; }
  h3 { color: #244f7f; font-size: 12.4pt; line-height: 1.3; margin: 7mm 0 3mm; }
  h4 { color: #1d3f66; font-size: 11.6pt; line-height: 1.3; margin: 6mm 0 2.5mm; padding: 1.2mm 0 1.2mm 3mm; border-left: 1.2mm solid var(--blue); background: #f1f6fb; }
  .keep-block { break-inside: avoid; page-break-inside: avoid; margin: 0 0 5mm; }
  p { margin: 0 0 3.4mm; text-align: justify; hyphens: auto; orphans: 3; widows: 3; }
  li { margin: 1.2mm 0; text-align: justify; hyphens: auto; orphans: 3; widows: 3; }
  ul, ol { margin: 2.5mm 0 4mm; padding-left: 7mm; }
  strong { color: #172b43; font-weight: 700; }
  hr { border: 0; border-top: .3mm solid #cbd5e1; margin: 8mm 0; }
  blockquote { margin: 4mm 0 5mm; padding: 3.5mm 5mm; background: var(--panel); border-left: 1.2mm solid var(--blue); color: #334155; break-inside: avoid; }
  blockquote p:last-child { margin-bottom: 0; }
  code { color: #17365d; background: #eef3f8; border: .2mm solid #d5e0eb; border-radius: 1mm; font-family: "Consolas", "Courier New", monospace; font-size: 8.7pt; padding: .2mm .8mm; overflow-wrap: anywhere; }
  pre { background: #f3f6f9; border: .25mm solid #cbd5e1; border-left: 1.1mm solid var(--blue); margin: 4mm 0 5mm; padding: 4mm; white-space: pre-wrap; overflow-wrap: anywhere; break-inside: avoid; font-size: 8.4pt; }
  pre code { background: transparent; border: 0; color: #1e293b; padding: 0; }
  table { width: 100%; border-collapse: collapse; border: .25mm solid #aebdce; font-family: "Arial", sans-serif; font-size: 8.25pt; line-height: 1.35; margin: 4mm 0 6mm; }
  thead { display: table-header-group; }
  th { background: var(--navy); color: #fff; font-weight: 700; padding: 2.4mm 2.7mm; text-align: left; vertical-align: top; }
  td { border: .2mm solid #cbd5e1; color: #29384a; padding: 2.2mm 2.7mm; text-align: left; vertical-align: top; overflow-wrap: anywhere; }
  tbody tr:nth-child(even) td { background: #f5f8fb; }
  tr { break-inside: avoid; page-break-inside: avoid; }
  td.num, th.num { text-align: right; white-space: nowrap; }
  img { display: block; max-width: 92%; max-height: 190mm; width: auto; height: auto; margin: 5mm auto; border: .25mm solid #cbd5e1; padding: 2mm; break-inside: avoid; }
  .diagram { break-inside: avoid; }

  /* Indicadores del resumen: mismo lenguaje visual que el bloque de metadatos de la portada */
  .stat-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 3mm; margin: 4mm 0 6mm; font-family: "Arial", sans-serif; break-inside: avoid; }
  .stat { background: var(--panel); border-left: 1.2mm solid var(--blue); padding: 3mm 4mm; }
  .stat .stat-num { display: block; color: var(--navy); font-size: 17pt; font-weight: 700; line-height: 1.1; }
  .stat .stat-lbl { display: block; color: var(--muted); font-size: 7.3pt; letter-spacing: .07em; text-transform: uppercase; margin-top: 1mm; }
  .badge { display: inline-block; white-space: nowrap; border-radius: 1mm; padding: .3mm 1.8mm; font-family: "Arial", sans-serif; font-size: 7.3pt; font-weight: 700; text-transform: uppercase; letter-spacing: .04em; }
  .bar { background: #e3eaf2; height: 2.4mm; width: 100%; min-width: 22mm; }
  .bar > span { display: block; background: var(--blue); height: 100%; }
  .muted { color: var(--muted); }
  .empty-note { color: var(--muted); font-style: italic; }
  .document-control { margin-top: 12mm; border-top: .6mm solid var(--navy); padding-top: 4mm; color: var(--muted); font-family: "Arial", sans-serif; font-size: 8.3pt; break-inside: avoid; }
  .document-control strong { color: var(--navy); }
  @media screen {
    body { background: #e8edf3; padding: 20px; }
    .cover, .toc, .content { background: #fff; box-shadow: 0 2px 14px rgba(15, 23, 42, .14); margin: 0 auto 20px; max-width: 210mm; }
    .toc, .content { padding: 22mm 20mm; }
  }
"""


# ── Utilidades de texto ──────────────────────────────────────────────────────
def esc(value) -> str:
    """Escapa texto de usuario para insertarlo en HTML."""
    return _html.escape('' if value is None else str(value), quote=True)


def _css_string(value) -> str:
    """Texto seguro para ``content: "..."`` dentro de <style> (sin comillas, barras ni etiquetas)."""
    text = re.sub(r'[\\"<>&\r\n]', ' ', str(value or ''))
    return re.sub(r'\s+', ' ', text).strip()[:80]


def fmt_date(now: datetime = None) -> str:
    now = now or datetime.now()
    return f'{now.day:02d} de {_MONTHS_ES[now.month]} de {now.year}, {now.hour:02d}:{now.minute:02d}'


def plural(n: int, singular: str, plural_form: str = None) -> str:
    return f'{n} {singular if n == 1 else (plural_form or singular + "s")}'


def short_path(path: str, keep: int = 2) -> str:
    """'a/b/c/d.py' → '…/c/d.py' (solo para texto auxiliar; las tablas usan la ruta completa)."""
    parts = str(path or '').replace('\\', '/').split('/')
    return '/'.join(parts) if len(parts) <= keep else '…/' + '/'.join(parts[-keep:])


# ── Componentes HTML ─────────────────────────────────────────────────────────
def stat_grid(items) -> str:
    """items: [(valor, etiqueta), ...]  → cuadrícula de indicadores."""
    cells = ''.join(
        f'<div class="stat"><span class="stat-num">{esc(v)}</span><span class="stat-lbl">{esc(lbl)}</span></div>'
        for v, lbl in items
    )
    return f'<div class="stat-grid">{cells}</div>'


def level_badge(level: str) -> str:
    key = (level or '').lower().replace('í', 'i')
    bg, fg = LEVEL_COLORS.get(key, ('#e9eef4', '#334155'))
    return f'<span class="badge" style="background:{bg};color:{fg}">{esc(level)}</span>'


def table(headers, rows, numeric_cols=(), raw_cols=()) -> str:
    """
    Tabla con el estilo del PDF técnico.

    headers: lista de textos de cabecera.
    rows: lista de listas de celdas. Las celdas se escapan salvo las columnas en
          ``raw_cols`` (índices), que ya traen HTML generado por la aplicación.
    numeric_cols: índices alineados a la derecha.
    """
    head = ''.join(
        f'<th class="{"num" if i in numeric_cols else ""}">{esc(h)}</th>' for i, h in enumerate(headers)
    )
    body = []
    for row in rows:
        cells = []
        for i, cell in enumerate(row):
            content = cell if i in raw_cols else esc(cell)
            cells.append(f'<td class="{"num" if i in numeric_cols else ""}">{content}</td>')
        body.append('<tr>' + ''.join(cells) + '</tr>')
    return f'<table><thead><tr>{head}</tr></thead><tbody>{"".join(body)}</tbody></table>'


def bullet_list(items) -> str:
    return '<ul>' + ''.join(f'<li>{esc(i)}</li>' for i in items) + '</ul>'


def note(text: str) -> str:
    return f'<blockquote><p>{esc(text)}</p></blockquote>'


def empty(text: str) -> str:
    return f'<p class="empty-note">{esc(text)}</p>'


_DATA_IMG_RE = re.compile(
    r'<img\b[^>]*?\bsrc=["\'](data:image/(?:png|jpeg|gif|svg\+xml);base64,[A-Za-z0-9+/=]+)["\']',
    re.IGNORECASE,
)
_PLANTTEXT_IMG_RE = re.compile(
    r'<img\b[^>]*?\bsrc=["\'](https://www\.planttext\.com/plantuml/png/[A-Za-z0-9_~\-]+)["\']',
    re.IGNORECASE,
)


def safe_diagram_html(raw, alt: str = 'Diagrama') -> str:
    """
    Extrae únicamente la imagen de un diagrama generado por la aplicación.

    El análisis de base de datos llega desde el navegador, así que su HTML no es de
    confianza y WeasyPrint seguiría cualquier URL que contuviera. Solo se conserva una
    imagen en data URI o servida por PlantText (los dos orígenes que genera la app);
    el resto (enlaces, estilos, otras URLs) se descarta. Devuelve '' si no hay imagen válida.
    """
    text = str(raw or '')
    match = _DATA_IMG_RE.search(text) or _PLANTTEXT_IMG_RE.search(text)
    if not match:
        return ''
    return f'<img src="{match.group(1)}" alt="{esc(alt)}">'


def percent_bar(pct: float) -> str:
    width = max(0.0, min(100.0, float(pct or 0)))
    return f'<div class="bar"><span style="width:{width:.1f}%"></span></div>'


# ── Ensamblado del documento ─────────────────────────────────────────────────
def _inject_ids_and_toc(body_html: str):
    headings = []
    counter = [0]

    def repl(match):
        counter[0] += 1
        tag, content = match.group(1), match.group(2)
        plain = re.sub(r'<[^>]+>', '', _html.unescape(content)).strip()
        headings.append((int(tag[1]), plain, counter[0]))
        return f'<{tag} id="sec{counter[0]}">{content}</{tag}>'

    body_html = re.sub(r'<(h[123])(?:\s[^>]*)?>(.*?)</\1>', repl, body_html, flags=re.DOTALL | re.IGNORECASE)
    if headings:
        items = ''.join(
            f'<li class="toc-h{lvl}"><a href="#sec{sid}"><span>{esc(text)}</span></a></li>'
            for lvl, text, sid in headings
        )
        toc = f'<ol class="toc-list">{items}</ol>'
    else:
        toc = '<p class="toc-empty">Sin secciones.</p>'
    return body_html, toc


def render_report(*, kicker: str, title: str, subtitle: str, purpose: str,
                  meta: list, sections_html: str, header_label: str,
                  footer_label: str, brand_line: str = 'Edición técnica generada por AutoDocs AI',
                  control_text: str = '') -> str:
    """
    Construye el documento completo.

    meta: [(etiqueta, valor), ...] para la rejilla de la portada (se escapan).
    sections_html: cuerpo del documento. Los títulos <h1>/<h2>/<h3> alimentan el índice.
    """
    css = (REPORT_CSS
           .replace('__HEADER__', _css_string(header_label))
           .replace('__TITLE__', _css_string(title))
           .replace('__FOOTER__', _css_string(footer_label)))
    body, toc = _inject_ids_and_toc(sections_html)
    meta_html = ''.join(f'<div><strong>{esc(k)}</strong>{esc(v)}</div>' for k, v in meta)
    control = (f'<div class="document-control"><strong>Control del documento.</strong> {esc(control_text)}</div>'
               if control_text else '')
    return f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{esc(title)} — {esc(kicker)}</title>
<style>{css}</style>
</head>
<body>
  <section class="cover">
    <div class="cover-kicker">{esc(kicker)}</div>
    <h1>{esc(title)}</h1>
    <p class="cover-subtitle">{esc(subtitle)}</p>
    <div class="cover-rule"></div>
    <p class="cover-purpose">{esc(purpose)}</p>
    <div class="cover-spacer"></div>
    <div class="cover-meta">{meta_html}</div>
    <div class="cover-footer">{esc(brand_line)}</div>
  </section>

  <section class="toc">
    <h1 class="toc-title">Índice general</h1>
    <p class="toc-intro">Contenido del documento con referencia de página.</p>
    {toc}
  </section>

  <main class="content">
    {body}
    {control}
  </main>
</body>
</html>"""


# ── Conversión a PDF ─────────────────────────────────────────────────────────
def html_to_pdf_bytes(html: str) -> bytes:
    """Convierte el HTML a PDF con WeasyPrint; lanza excepción si no se puede."""
    from services.exporter import _configure_native_libraries
    _configure_native_libraries()
    from weasyprint import HTML
    pdf = HTML(string=html).write_pdf()
    if not pdf or not pdf.startswith(b'%PDF'):
        raise RuntimeError('WeasyPrint generó un PDF inválido')
    return pdf


def render_pdf_or_html(html: str):
    """
    Devuelve ``(contenido_bytes, mimetype, extension)``.

    Intenta PDF; si falla devuelve el mismo documento como HTML para que la
    persona no se quede sin su reporte (mismo criterio que el exportador técnico).
    """
    try:
        return html_to_pdf_bytes(html), 'application/pdf', 'pdf'
    except Exception as exc:  # noqa: BLE001 - cualquier fallo de las librerías nativas
        print(f'[report_pdf] No se pudo generar PDF, se entrega HTML: {exc}')
        return html.encode('utf-8'), 'text/html; charset=utf-8', 'html'


def safe_filename(name: str, suffix: str, ext: str) -> str:
    """Nombre de descarga seguro: ``<nombre>_<sufijo>_<fecha-hora>.<ext>`` (el sufijo es opcional)."""
    clean = re.sub(r'[^\w\-.]', '_', str(name or '').strip())
    clean = re.sub(r'_+', '_', clean).strip('_.') or 'proyecto'
    stamp = datetime.now().strftime('%Y-%m-%d_%H-%M-%S')
    return '_'.join(p for p in (clean, suffix, stamp) if p) + f'.{ext}'

"""Отчёты и обмен данными: экспорт в Excel/PDF и импорт реестра из Excel."""
import os
from datetime import datetime

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from database import STATUSES, to_display, to_iso

# Столбцы файла реестра: (заголовок в Excel, поле в базе данных)
REGISTRY_COLUMNS = [
    ("Код", "code"), ("Атауы", "name"), ("Түрі", "type"), ("Нысан", "site"),
    ("Өндіруші", "manufacturer"), ("Үлгісі", "model"), ("Сериялық нөмір", "serial"),
    ("Орнатылған күні", "install_date"),
    ("Қысым min", "p_min"), ("Қысым max", "p_max"),
    ("Темп. min", "t_min"), ("Темп. max", "t_max"),
    ("Күйі", "status"), ("P", "prob"), ("I", "impact"),
    ("Соңғы ТО", "last_service"), ("Келесі ТО", "next_service"),
    ("Жауапты маман", "responsible"),
]
DATE_FIELDS = ("install_date", "last_service", "next_service")

_HEADER_FILL = PatternFill("solid", fgColor="2F5FE8")
_FONTS_READY = False


# ----------------------------------------------------------------- Excel

def _style_sheet(ws, header_row: int, n_columns: int):
    for col in range(1, n_columns + 1):
        cell = ws.cell(row=header_row, column=col)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = _HEADER_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center")
        width = max(len(str(c.value or "")) for c in ws[get_column_letter(col)])
        ws.column_dimensions[get_column_letter(col)].width = min(max(width + 3, 10), 45)
    ws.freeze_panes = ws.cell(row=header_row + 1, column=1)


def export_table_xlsx(path, title, subtitle, headers, rows, summary=()):
    """Универсальный отчёт: заголовок, период, сводка и таблица."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Есеп"
    ws.append([title])
    ws["A1"].font = Font(bold=True, size=14)
    ws.append([subtitle])
    for line in summary:
        ws.append([line])
    ws.append([])
    ws.append(list(headers))
    header_row = ws.max_row
    for row in rows:
        ws.append(list(row))
    _style_sheet(ws, header_row, len(headers))
    ws.column_dimensions["A"].width = max(ws.column_dimensions["A"].width, 14)
    wb.save(path)


def export_equipment_xlsx(path, rows):
    """Экспорт реестра оборудования (этот же формат читает импорт)."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Жабдықтар"
    ws.append([title for title, _ in REGISTRY_COLUMNS])
    for r in rows:
        ws.append([to_display(r[field]) if field in DATE_FIELDS else r[field]
                   for _, field in REGISTRY_COLUMNS])
    _style_sheet(ws, 1, len(REGISTRY_COLUMNS))
    wb.save(path)


def _cell_date(value):
    """Дата из ячейки Excel: объект даты или текст ДД.ММ.ГГГГ. '' — пусто, None — ошибка."""
    if value in (None, ""):
        return ""
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d")
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return to_iso(str(value))


def import_equipment_xlsx(db, path):
    """Импорт реестра из Excel. Возвращает (добавлено, список сообщений об ошибках)."""
    wb = load_workbook(path, read_only=True, data_only=True)
    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))
    wb.close()
    if not rows:
        return 0, ["Файл бос"]

    header = [str(h).strip() if h is not None else "" for h in rows[0]]
    by_title = dict(REGISTRY_COLUMNS)
    positions = {by_title[h]: i for i, h in enumerate(header) if h in by_title}
    missing = [t for t, f in REGISTRY_COLUMNS[:4] if f not in positions]
    if missing:
        return 0, ["Міндетті бағандар табылмады: " + ", ".join(missing)]

    added, errors = 0, []
    for number, row in enumerate(rows[1:], start=2):
        if not any(v not in (None, "") for v in row):
            continue                                   # пустая строка
        data = {}
        try:
            for field, pos in positions.items():
                value = row[pos] if pos < len(row) else None
                if field in DATE_FIELDS:
                    value = _cell_date(value)
                    if value is None:
                        raise ValueError("күн пішімі КК.АА.ЖЖЖЖ болуы керек")
                elif field in ("p_min", "p_max", "t_min", "t_max"):
                    if value in (None, ""):
                        continue                       # останется значение по умолчанию
                    value = float(str(value).replace(",", "."))
                elif field in ("prob", "impact"):
                    value = int(float(value)) if value not in (None, "") else 1
                    if not 1 <= value <= 5:
                        raise ValueError("P және I 1–5 аралығында болуы керек")
                else:
                    value = "" if value is None else str(value).strip()
                data[field] = value
            if data.get("status") not in STATUSES:
                data["status"] = STATUSES[0]
            db.add_equipment(data)
            added += 1
        except (ValueError, TypeError) as error:
            errors.append(f"{number}-жол: {error}")
    return added, errors


# ------------------------------------------------------------------- PDF

def _register_fonts():
    """Подключает шрифт с казахскими буквами (DejaVu Sans из matplotlib или Arial)."""
    global _FONTS_READY
    if _FONTS_READY:
        return
    candidates = []
    try:
        import matplotlib
        base = os.path.join(matplotlib.get_data_path(), "fonts", "ttf")
        candidates.append((os.path.join(base, "DejaVuSans.ttf"),
                           os.path.join(base, "DejaVuSans-Bold.ttf")))
    except ImportError:
        pass
    win_fonts = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
    candidates.append((os.path.join(win_fonts, "arial.ttf"),
                       os.path.join(win_fonts, "arialbd.ttf")))
    for regular, bold in candidates:
        if os.path.exists(regular) and os.path.exists(bold):
            pdfmetrics.registerFont(TTFont("IW", regular))
            pdfmetrics.registerFont(TTFont("IW-Bold", bold))
            _FONTS_READY = True
            return
    raise RuntimeError("PDF үшін кирилл қарпі табылмады (DejaVu Sans немесе Arial)")


def export_table_pdf(path, title, subtitle, headers, rows, summary=()):
    """Отчёт в PDF: альбомный A4, таблица с повторяющейся шапкой."""
    _register_fonts()
    title_style = ParagraphStyle("title", fontName="IW-Bold", fontSize=16, leading=20)
    text_style = ParagraphStyle("text", fontName="IW", fontSize=10, leading=14,
                                textColor=colors.HexColor("#475569"))
    cell_style = ParagraphStyle("cell", fontName="IW", fontSize=9, leading=11)
    head_style = ParagraphStyle("head", fontName="IW-Bold", fontSize=9, leading=11,
                                textColor=colors.white)

    doc = SimpleDocTemplate(path, pagesize=landscape(A4), title=title,
                            leftMargin=15 * mm, rightMargin=15 * mm,
                            topMargin=14 * mm, bottomMargin=14 * mm)
    story = [Paragraph("InfraWatch AI 360", text_style),
             Paragraph(title, title_style), Spacer(1, 4),
             Paragraph(subtitle, text_style)]
    for line in summary:
        story.append(Paragraph(line, text_style))
    story.append(Spacer(1, 10))

    data = [[Paragraph(str(h), head_style) for h in headers]]
    for row in rows:
        data.append([Paragraph(str(v) if v is not None else "", cell_style) for v in row])
    if len(data) == 1:
        data.append([Paragraph("Дерек жоқ", cell_style)] + [""] * (len(headers) - 1))

    table = Table(data, repeatRows=1, colWidths=[doc.width / len(headers)] * len(headers))
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2F5FE8")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F3F6FB")]),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#D5DCE8")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(table)
    story.append(Spacer(1, 10))
    story.append(Paragraph(
        "Құрылған уақыты: " + datetime.now().strftime("%d.%m.%Y %H:%M"), text_style))
    doc.build(story)

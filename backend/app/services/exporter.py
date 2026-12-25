import io
import re
from pathlib import Path
from typing import Any
from uuid import UUID

from jinja2 import Environment, FileSystemLoader, select_autoescape
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "templates"
_jinja_env = Environment(
    loader=FileSystemLoader(str(TEMPLATE_DIR)),
    autoescape=select_autoescape(["html", "xml"]),
)

_THIN_SIDE = Side(border_style="thin", color="000000")
_BORDER = Border(left=_THIN_SIDE, right=_THIN_SIDE, top=_THIN_SIDE, bottom=_THIN_SIDE)
_YELLOW_FILL = PatternFill(fill_type="solid", fgColor="FFF200")
_BLUE_FILL = PatternFill(fill_type="solid", fgColor="DCE6F1")
_GRAY_FILL = PatternFill(fill_type="solid", fgColor="E5E7EB")
_FONT_NAME = "Times New Roman"


def sanitize_filename(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("_")
    return cleaned or "export"


def _write_banner_rows(ws, total_cols: int, banner: dict[str, str], assessment_name: str) -> None:
    last_col = get_column_letter(max(total_cols, 6))
    rows_text = [
        (1, banner["institute_name"], Font(name=_FONT_NAME, size=14, bold=True)),
        (2, banner.get("school_name", ""), Font(name=_FONT_NAME, size=11, bold=True)),
        (
            3,
            f"Programme: {banner['programme']}   |   Branch: {banner['branch']}   |   Year: {banner['year']}",
            Font(name=_FONT_NAME, size=10, bold=False),
        ),
        (
            4,
            f"Semester: {banner['semester']}   |   Academic Year: {banner['academic_year']}",
            Font(name=_FONT_NAME, size=10, bold=False),
        ),
        (5, f"Assessment: {assessment_name}", Font(name=_FONT_NAME, size=10, bold=True)),
        (
            6,
            f"Subject: {banner['subject_name']}   |   Name of the Faculty: {banner['faculty_name']}",
            Font(name=_FONT_NAME, size=10, bold=True),
        ),
    ]
    for row_idx, text, font in rows_text:
        ws.merge_cells(f"A{row_idx}:{last_col}{row_idx}")
        cell = ws.cell(row=row_idx, column=1, value=text)
        cell.font = font
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        for c in range(1, max(total_cols, 6) + 1):
            ws.cell(row=row_idx, column=c).border = _BORDER


def _populate_raw_marks_sheet(
    ws,
    banner: dict[str, str],
    assessment_name: str,
    total_paper_marks: float,
    questions: list[dict[str, Any]],
    students: list[dict[str, Any]],
    marks_lookup: dict[tuple[str, str], float | None],
) -> tuple[int, int, int, int, int]:
    """Write Raw_Marks tab matching exact NMIMS layout.

    Returns (first_q_col_idx, last_q_col_idx, co_row, max_marks_row, first_student_row).
    """
    first_q_col = 6  # Column F
    last_q_col = first_q_col + max(len(questions) - 1, 0)
    label_col = last_q_col + 1 if questions else 6
    total_cols = label_col

    _write_banner_rows(ws, total_cols, banner, assessment_name)

    # Stacked header rows: 8=Question, 9=Part, 10=CO, 11=Total Marks
    q_row, p_row, co_row, m_row = 8, 9, 10, 11
    first_student_row = 12

    fixed_headers = [
        (1, "Sr. No."),
        (2, "Roll No."),
        (3, "Sap No."),
        (4, "Name of Student"),
    ]
    for col_idx, title in fixed_headers:
        ws.merge_cells(start_row=q_row, start_column=col_idx, end_row=m_row, end_column=col_idx)
        cell = ws.cell(row=q_row, column=col_idx, value=title)
        cell.font = Font(name=_FONT_NAME, size=10, bold=True)
        cell.fill = _GRAY_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        for r in range(q_row, m_row + 1):
            ws.cell(row=r, column=col_idx).border = _BORDER

    ws.merge_cells(start_row=q_row, start_column=5, end_row=co_row, end_column=5)
    max_lbl = ws.cell(row=q_row, column=5, value="Max Marks")
    max_lbl.font = Font(name=_FONT_NAME, size=10, bold=True)
    max_lbl.fill = _GRAY_FILL
    max_lbl.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for r in range(q_row, m_row + 1):
        ws.cell(row=r, column=5).border = _BORDER
    max_val_cell = ws.cell(row=m_row, column=5, value=total_paper_marks)
    max_val_cell.font = Font(name=_FONT_NAME, size=10, bold=True)
    max_val_cell.fill = _GRAY_FILL
    max_val_cell.alignment = Alignment(horizontal="center", vertical="center")

    for idx, q in enumerate(questions):
        c = first_q_col + idx
        for r, val in [
            (q_row, q["question_label"]),
            (p_row, q["part_label"]),
            (co_row, int(q["co_number"])),
            (m_row, float(q["max_marks"])),
        ]:
            cell = ws.cell(row=r, column=c, value=val)
            cell.font = Font(name=_FONT_NAME, size=10, bold=True)
            cell.fill = _YELLOW_FILL
            cell.alignment = Alignment(horizontal="center", vertical="center")
            cell.border = _BORDER

    for r, val in [(q_row, "Question"), (p_row, "Part"), (co_row, "CO"), (m_row, "Total Marks")]:
        cell = ws.cell(row=r, column=label_col, value=val)
        cell.font = Font(name=_FONT_NAME, size=9, bold=True)
        cell.fill = _YELLOW_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = _BORDER

    for s_idx, s in enumerate(students):
        r = first_student_row + s_idx
        ws.cell(row=r, column=1, value=s["sr_no"]).alignment = Alignment(horizontal="center")
        ws.cell(row=r, column=2, value=s["roll_no"]).alignment = Alignment(horizontal="center")
        sap_cell = ws.cell(row=r, column=3, value=str(s["sap_no"]))
        sap_cell.number_format = "@"
        sap_cell.alignment = Alignment(horizontal="center")
        ws.cell(row=r, column=4, value=s["full_name"]).alignment = Alignment(horizontal="left")
        ws.cell(row=r, column=5, value=total_paper_marks).alignment = Alignment(horizontal="center")

        for c in range(1, label_col + 1):
            cell = ws.cell(row=r, column=c)
            cell.font = Font(name=_FONT_NAME, size=10)
            cell.border = _BORDER

        for q_idx, q in enumerate(questions):
            c = first_q_col + q_idx
            val = marks_lookup.get((s["id"], q["id"]))
            cell = ws.cell(row=r, column=c, value=val if val is not None else None)
            cell.alignment = Alignment(horizontal="center")

        # Live Excel formula in rightmost "Total Marks" column
        if questions:
            q_start = get_column_letter(first_q_col)
            q_end = get_column_letter(last_q_col)
            tot_cell = ws.cell(
                row=r,
                column=label_col,
                value=f'=IF(COUNT({q_start}{r}:{q_end}{r})=0,"",SUM({q_start}{r}:{q_end}{r}))',
            )
            tot_cell.font = Font(name=_FONT_NAME, size=10, bold=True)
            tot_cell.alignment = Alignment(horizontal="center")
            tot_cell.border = _BORDER

    # Column widths & freeze panes
    ws.column_dimensions["A"].width = 7
    ws.column_dimensions["B"].width = 10
    ws.column_dimensions["C"].width = 15
    ws.column_dimensions["D"].width = 28
    ws.column_dimensions["E"].width = 11
    for idx in range(len(questions)):
        ws.column_dimensions[get_column_letter(first_q_col + idx)].width = 8
    ws.column_dimensions[get_column_letter(label_col)].width = 12

    ws.freeze_panes = "F12"
    ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
    ws.page_setup.paperSize = ws.PAPERSIZE_A3 if len(questions) > 14 else ws.PAPERSIZE_A4
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.print_title_rows = "1:11"

    return first_q_col, last_q_col, co_row, m_row, first_student_row


def build_raw_marks_xlsx(
    banner: dict[str, str],
    assessment_name: str,
    total_paper_marks: float,
    questions: list[dict[str, Any]],
    students: list[dict[str, Any]],
    marks_lookup: dict[tuple[str, str], float | None],
) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Raw_Marks"
    _populate_raw_marks_sheet(
        ws, banner, assessment_name, total_paper_marks, questions, students, marks_lookup
    )
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf.getvalue()


def build_dual_co_attainment_xlsx(
    co_summary: dict[str, Any],
    questions: list[dict[str, Any]],
    students_raw: list[dict[str, Any]],
    marks_lookup: dict[tuple[str, str], float | None],
) -> bytes:
    """Build 2-tab workbook: Raw_Marks + CO_Attainment with live SUMIF/IF Excel formulas."""
    wb = Workbook()
    ws_raw = wb.active
    ws_raw.title = "Raw_Marks"

    banner = co_summary["banner"]
    assessment_name = co_summary["assessment_name"]
    total_paper_marks = float(co_summary["total_paper_marks"])
    cos = co_summary["cos"]

    first_q_col, last_q_col, co_row, m_row, first_student_row = _populate_raw_marks_sheet(
        ws_raw,
        banner,
        assessment_name,
        total_paper_marks,
        questions,
        students_raw,
        marks_lookup,
    )

    ws = wb.create_sheet(title="CO_Attainment")
    co_count = len(cos)
    total_cols = 4 + (co_count * 2) + co_count

    _write_banner_rows(ws, total_cols, banner, assessment_name)

    hdr_top, hdr_sub = 8, 9
    for col_idx, title in [
        (1, "Sr. No."),
        (2, "Roll No."),
        (3, "Sap No."),
        (4, "Name of Student"),
    ]:
        ws.merge_cells(start_row=hdr_top, start_column=col_idx, end_row=hdr_sub, end_column=col_idx)
        cell = ws.cell(row=hdr_top, column=col_idx, value=title)
        cell.font = Font(name=_FONT_NAME, size=10, bold=True)
        cell.fill = _GRAY_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.cell(row=hdr_top, column=col_idx).border = _BORDER
        ws.cell(row=hdr_sub, column=col_idx).border = _BORDER

    for i, co in enumerate(cos):
        ach_col = 5 + i * 2
        wgt_col = ach_col + 1
        for col_idx, text in [
            (ach_col, f"CO{co['co_number']}\nAchieved"),
            (wgt_col, f"CO{co['co_number']}\nWeightage"),
        ]:
            ws.merge_cells(start_row=hdr_top, start_column=col_idx, end_row=hdr_sub, end_column=col_idx)
            cell = ws.cell(row=hdr_top, column=col_idx, value=text)
            cell.font = Font(name=_FONT_NAME, size=9, bold=True)
            cell.fill = _GRAY_FILL
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            ws.cell(row=hdr_top, column=col_idx).border = _BORDER
            ws.cell(row=hdr_sub, column=col_idx).border = _BORDER

    pct_start_col = 5 + co_count * 2
    pct_end_col = pct_start_col + co_count - 1
    ws.merge_cells(
        start_row=hdr_top, start_column=pct_start_col, end_row=hdr_top, end_column=pct_end_col
    )
    pct_hdr = ws.cell(row=hdr_top, column=pct_start_col, value="% CO ACHIEVED")
    pct_hdr.font = Font(name=_FONT_NAME, size=10, bold=True)
    pct_hdr.fill = _BLUE_FILL
    pct_hdr.alignment = Alignment(horizontal="center", vertical="center")
    for c in range(pct_start_col, pct_end_col + 1):
        ws.cell(row=hdr_top, column=c).fill = _BLUE_FILL
        ws.cell(row=hdr_top, column=c).border = _BORDER

    for i, co in enumerate(cos):
        c = pct_start_col + i
        sub = ws.cell(row=hdr_sub, column=c, value=f"CO {co['co_number']}")
        sub.font = Font(name=_FONT_NAME, size=9, bold=True)
        sub.fill = _BLUE_FILL
        sub.alignment = Alignment(horizontal="center", vertical="center")
        sub.border = _BORDER

    q_start_letter = get_column_letter(first_q_col)
    q_end_letter = get_column_letter(last_q_col)

    for s_idx, s in enumerate(students_raw):
        r = 10 + s_idx
        raw_r = first_student_row + s_idx
        ws.cell(row=r, column=1, value=s["sr_no"]).alignment = Alignment(horizontal="center")
        ws.cell(row=r, column=2, value=s["roll_no"]).alignment = Alignment(horizontal="center")
        sap_cell = ws.cell(row=r, column=3, value=str(s["sap_no"]))
        sap_cell.number_format = "@"
        sap_cell.alignment = Alignment(horizontal="center")
        ws.cell(row=r, column=4, value=s["full_name"]).alignment = Alignment(horizontal="left")

        for c in range(1, 5):
            cell = ws.cell(row=r, column=c)
            cell.font = Font(name=_FONT_NAME, size=10)
            cell.border = _BORDER

        for i, co in enumerate(cos):
            co_num = int(co["co_number"])
            ach_col = 5 + i * 2
            wgt_col = ach_col + 1
            pct_col = pct_start_col + i

            if questions:
                ach_formula = (
                    f"=SUMIF(Raw_Marks!${q_start_letter}${co_row}:${q_end_letter}${co_row},"
                    f"{co_num},Raw_Marks!{q_start_letter}{raw_r}:{q_end_letter}{raw_r})"
                )
                wgt_formula = (
                    f"=SUMIF(Raw_Marks!${q_start_letter}${co_row}:${q_end_letter}${co_row},"
                    f"{co_num},Raw_Marks!${q_start_letter}${m_row}:${q_end_letter}${m_row})"
                )
            else:
                ach_formula = 0
                wgt_formula = 0

            ach_cell = ws.cell(row=r, column=ach_col, value=ach_formula)
            wgt_cell = ws.cell(row=r, column=wgt_col, value=wgt_formula)
            ach_cell.number_format = "0.00"
            wgt_cell.number_format = "0.00"
            ach_cell.font = Font(name=_FONT_NAME, size=10)
            wgt_cell.font = Font(name=_FONT_NAME, size=10)
            ach_cell.alignment = Alignment(horizontal="center")
            wgt_cell.alignment = Alignment(horizontal="center")
            ach_cell.border = _BORDER
            wgt_cell.border = _BORDER

            ach_letter = get_column_letter(ach_col)
            wgt_letter = get_column_letter(wgt_col)
            pct_cell = ws.cell(
                row=r,
                column=pct_col,
                value=f"=IF({wgt_letter}{r}=0,0,({ach_letter}{r}/{wgt_letter}{r})*100)",
            )
            pct_cell.number_format = "0.00"
            pct_cell.font = Font(name=_FONT_NAME, size=10, bold=True)
            pct_cell.fill = _BLUE_FILL
            pct_cell.alignment = Alignment(horizontal="center")
            pct_cell.border = _BORDER

    ws.column_dimensions["A"].width = 7
    ws.column_dimensions["B"].width = 10
    ws.column_dimensions["C"].width = 15
    ws.column_dimensions["D"].width = 28
    for c in range(5, pct_start_col):
        ws.column_dimensions[get_column_letter(c)].width = 10
    for c in range(pct_start_col, pct_end_col + 1):
        ws.column_dimensions[get_column_letter(c)].width = 9

    ws.freeze_panes = "E10"
    ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
    ws.page_setup.paperSize = ws.PAPERSIZE_A3 if co_count > 6 else ws.PAPERSIZE_A4
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.print_title_rows = "1:9"

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf.getvalue()


def render_co_attainment_pdf(co_summary: dict[str, Any], paper_size: str | None = None) -> bytes:
    """Render CO Attainment Summary Sheet PDF strictly in memory via WeasyPrint."""
    from weasyprint import HTML  # lazy import so Windows dev without GTK can still run API

    co_count = len(co_summary["cos"])
    resolved_size = (paper_size or ("a3" if co_count > 6 else "a4")).lower()
    if resolved_size not in {"a3", "a4"}:
        resolved_size = "a4"

    template = _jinja_env.get_template("co_attainment_pdf.html")
    html_str = template.render(
        summary=co_summary,
        paper_size=resolved_size.upper(),
    )
    return HTML(string=html_str).write_pdf()


def render_raw_marks_pdf(
    banner: dict[str, str],
    assessment_name: str,
    total_paper_marks: float,
    questions: list[dict[str, Any]],
    students: list[dict[str, Any]],
    marks_lookup: dict[tuple[str, str], float | None],
    paper_size: str | None = None,
) -> bytes:
    from weasyprint import HTML

    resolved_size = (paper_size or ("a3" if len(questions) > 14 else "a4")).lower()
    if resolved_size not in {"a3", "a4"}:
        resolved_size = "a4"

    template = _jinja_env.get_template("raw_marks_pdf.html")
    html_str = template.render(
        banner=banner,
        assessment_name=assessment_name,
        total_paper_marks=total_paper_marks,
        questions=questions,
        students=students,
        marks_lookup=marks_lookup,
        paper_size=resolved_size.upper(),
    )
    return HTML(string=html_str).write_pdf()

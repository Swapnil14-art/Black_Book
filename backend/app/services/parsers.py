from collections import Counter
from dataclasses import dataclass
import io
import re
from typing import Any

import docx
import fitz  # PyMuPDF
import pandas as pd
import pdfplumber
from rapidfuzz import fuzz, process

COLUMN_ALIASES: dict[str, list[str]] = {
    "sr_no": ["sr no", "sr. no.", "s.no", "sno", "serial no", "serial number", "#"],
    "roll_no": ["roll no", "roll no.", "roll number", "roll_id", "roll"],
    "sap_no": [
        "sap no",
        "sap no.",
        "sap id",
        "sapid",
        "sap",
        "student id",
        "enrollment no",
        "prn",
    ],
    "full_name": [
        "name of student",
        "student name",
        "name",
        "full name",
        "candidate name",
    ],
}


def _norm_header(val: Any) -> str:
    s = str(val or "").strip().lower()
    s = re.sub(r"[^a-z0-9# ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _match_column(header: str) -> str | None:
    nh = _norm_header(header)
    if not nh:
        return None
    for canonical, aliases in COLUMN_ALIASES.items():
        if nh in [_norm_header(a) for a in aliases]:
            return canonical
    # Fuzzy fallback (score >= 85)
    best_field: str | None = None
    best_score = 0.0
    for canonical, aliases in COLUMN_ALIASES.items():
        match = process.extractOne(
            nh, [_norm_header(a) for a in aliases], scorer=fuzz.token_sort_ratio
        )
        if match and match[1] >= 85 and match[1] > best_score:
            best_score = float(match[1])
            best_field = canonical
    return best_field


def parse_student_list(data: bytes, filename: str) -> list[dict[str, Any]]:
    """Deterministically parse .xlsx or .csv student rosters without AI/OCR."""
    ext = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    if ext == "csv":
        raw_df = pd.read_csv(io.BytesIO(data), dtype=str, header=None, keep_default_na=False)
    elif ext in {"xlsx", "xls"}:
        raw_df = pd.read_excel(io.BytesIO(data), dtype=str, header=None, keep_default_na=False)
    else:
        raise ValueError(f"Unsupported student list format: .{ext}. Upload .xlsx or .csv.")

    # Detect header row within first 15 rows
    header_row_idx: int | None = None
    col_map: dict[int, str] = {}
    for idx in range(min(15, len(raw_df))):
        candidate_map: dict[int, str] = {}
        for col_idx, cell_val in enumerate(raw_df.iloc[idx].tolist()):
            matched = _match_column(cell_val)
            if matched and matched not in candidate_map.values():
                candidate_map[col_idx] = matched
        if "sap_no" in candidate_map.values() and "full_name" in candidate_map.values():
            header_row_idx = idx
            col_map = candidate_map
            break

    if header_row_idx is None:
        raise ValueError(
            "Could not detect required student columns (at minimum SAP No. and Name of Student)."
        )

    students: list[dict[str, Any]] = []
    seen_saps: dict[str, int] = {}
    next_sr = 1

    for row_idx in range(header_row_idx + 1, len(raw_df)):
        row_vals = [str(v or "").strip() for v in raw_df.iloc[row_idx].tolist()]
        if all(v == "" for v in row_vals):
            continue

        mapped: dict[str, str] = {}
        for col_idx, canonical in col_map.items():
            if col_idx < len(row_vals):
                mapped[canonical] = row_vals[col_idx]

        sap_no = mapped.get("sap_no", "").strip()
        full_name = re.sub(r"\s+", " ", mapped.get("full_name", "")).strip()
        roll_no = mapped.get("roll_no", "").strip()

        # Skip trailing summary rows (e.g., "Total Students: 65")
        if not sap_no or not full_name:
            continue
        if full_name.lower().startswith("total"):
            continue
        # Remove trailing ".0" sometimes added by Excel numeric formatting
        if re.fullmatch(r"\d+\.0", sap_no):
            sap_no = sap_no[:-2]

        if sap_no in seen_saps:
            raise ValueError(
                f"Duplicate SAP No. '{sap_no}' found at rows {seen_saps[sap_no]} and {row_idx + 1}."
            )
        seen_saps[sap_no] = row_idx + 1

        raw_sr = mapped.get("sr_no", "").strip()
        if raw_sr and re.fullmatch(r"\d+(\.0)?", raw_sr):
            sr_no = int(float(raw_sr))
        else:
            sr_no = next_sr
        next_sr = max(next_sr + 1, sr_no + 1)

        students.append(
            {
                "sr_no": sr_no,
                "roll_no": roll_no or f"R-{sr_no}",
                "sap_no": sap_no,
                "full_name": full_name,
            }
        )

    if not students:
        raise ValueError("No valid student rows found in the uploaded file.")
    return students


@dataclass
class ExtractedPage:
    page_number: int
    text: str
    passed_quality_gate: bool
    gate_reasons: list[str]
    image_bytes: bytes | None = None
    extraction_method: str = "pymupdf_pdfplumber"


def _table_to_markdown(rows: list[list[Any]]) -> str:
    if not rows:
        return ""
    cleaned = [[re.sub(r"\s+", " ", str(c or "")).strip() for c in r] for r in rows]
    max_cols = max(len(r) for r in cleaned)
    normalized = [r + [""] * (max_cols - len(r)) for r in cleaned]
    lines = ["| " + " | ".join(normalized[0]) + " |"]
    lines.append("| " + " | ".join(["---"] * max_cols) + " |")
    for r in normalized[1:]:
        lines.append("| " + " | ".join(r) + " |")
    return "\n".join(lines)


def extract_docx(data: bytes) -> tuple[str, int, str]:
    """Extract ALL ordered text & tables from .docx, including nested tables, sdt, and textboxes."""
    from lxml import etree

    w_ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    w_p = f"{{{w_ns}}}p"
    w_tbl = f"{{{w_ns}}}tbl"
    w_tr = f"{{{w_ns}}}tr"
    w_tc = f"{{{w_ns}}}tc"
    w_t = f"{{{w_ns}}}t"
    w_tab = f"{{{w_ns}}}tab"
    w_br = f"{{{w_ns}}}br"

    def _para_text(p_el: Any) -> str:
        chunks: list[str] = []
        for node in p_el.iter():
            if node.tag == w_t and node.text:
                chunks.append(node.text)
            elif node.tag == w_tab:
                chunks.append(" ")
            elif node.tag == w_br:
                chunks.append("\n")
        return re.sub(r"[ \t]+", " ", "".join(chunks)).strip()

    def _walk_container(el: Any, out: list[str], seen_tbls: set[int]) -> None:
        for child in el:
            if child.tag == w_p:
                # Emit any nested textboxes/tables inside this paragraph as well
                t = _para_text(child)
                # Avoid duplicating text that sits inside a nested table
                if t and not any(sub.tag == w_tbl for sub in child.iter()):
                    out.append(t)
                for sub_tbl in child.findall(f".//{w_tbl}"):
                    if id(sub_tbl) not in seen_tbls:
                        _emit_table(sub_tbl, out, seen_tbls)
            elif child.tag == w_tbl:
                if id(child) not in seen_tbls:
                    _emit_table(child, out, seen_tbls)
            else:
                _walk_container(child, out, seen_tbls)

    def _emit_table(tbl_el: Any, out: list[str], seen_tbls: set[int]) -> None:
        seen_tbls.add(id(tbl_el))
        rows: list[list[str]] = []
        for tr in tbl_el.findall(w_tr):
            row_cells: list[str] = []
            for tc in tr.findall(w_tc):
                cell_parts: list[str] = []
                _walk_container(tc, cell_parts, seen_tbls)
                row_cells.append(" ".join(p for p in cell_parts if p).strip())
            if any(row_cells):
                rows.append(row_cells)
        if rows:
            md = _table_to_markdown(rows)
            if md:
                out.append(md)

    document = docx.Document(io.BytesIO(data))
    parts: list[str] = []
    seen_tbls: set[int] = set()

    for section in document.sections[:1]:
        header_text = "\n".join(p.text.strip() for p in section.header.paragraphs if p.text.strip())
        if header_text:
            parts.append(header_text)

    _walk_container(document.element.body, parts, seen_tbls)

    # Safety net: if XML has extra <w:t> text inside unsupported shapes/drawings, append raw fallback
    result = "\n\n".join(parts)
    if len(re.sub(r"\s+", "", result)) < 200:
        import zipfile

        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            if "word/document.xml" in zf.namelist():
                root = etree.fromstring(zf.read("word/document.xml"))
                all_text = " ".join(el.text for el in root.findall(f".//{w_t}") if el.text).strip()
                if len(all_text) > len(result):
                    result = all_text

    return result, 1, "python_docx"


def _evaluate_quality_gate(
    text: str,
    image_coverage: float,
    tables: list[list[list[Any]]],
) -> tuple[bool, list[str]]:
    reasons: list[str] = []
    compact = re.sub(r"\s+", "", text)
    char_count = len(compact)

    if char_count < 100:
        reasons.append(f"low_char_count:{char_count}")

    if char_count > 0:
        corrupt_hits = len(re.findall(r"(\ufffd|\(cid:\d+\)|[\x00-\x08\x0b\x0c\x0e-\x1f])", text))
        corrupt_ratio = corrupt_hits / char_count
        if corrupt_ratio > 0.02:
            reasons.append(f"corrupt_glyph_ratio:{corrupt_ratio:.3f}")

        tokens = [t for t in text.split() if t]
        if tokens:
            avg_len = sum(len(t) for t in tokens) / len(tokens)
            if avg_len < 2 or avg_len > 25:
                reasons.append(f"token_length_anomaly:{avg_len:.1f}")

    if image_coverage > 0.60 and char_count < 300:
        reasons.append(f"high_image_coverage:{image_coverage:.2f}")

    for tbl in tables:
        cells = [str(c or "").strip() for r in tbl for c in r]
        if cells:
            empty_ratio = sum(1 for c in cells if not c) / len(cells)
            if empty_ratio > 0.85:
                reasons.append(f"empty_table_ratio:{empty_ratio:.2f}")
                break

    return (len(reasons) == 0), reasons


def extract_pdf_pages(data: bytes) -> list[ExtractedPage]:
    """Extract each PDF page using PyMuPDF + pdfplumber and evaluate per-page quality gate."""
    doc = fitz.open(stream=data, filetype="pdf")
    pages: list[ExtractedPage] = []

    with pdfplumber.open(io.BytesIO(data)) as plumber_pdf:
        for i in range(len(doc)):
            fitz_page = doc[i]
            text = fitz_page.get_text("text") or ""

            page_area = max(fitz_page.rect.width * fitz_page.rect.height, 1.0)
            img_area = 0.0
            for img_info in fitz_page.get_image_info():
                bbox = img_info.get("bbox")
                if bbox and len(bbox) == 4:
                    img_area += max(0.0, (bbox[2] - bbox[0]) * (bbox[3] - bbox[1]))
            image_coverage = min(img_area / page_area, 1.0)

            tables_md: list[str] = []
            raw_tables: list[list[list[Any]]] = []
            if i < len(plumber_pdf.pages):
                try:
                    raw_tables = plumber_pdf.pages[i].extract_tables() or []
                    for tbl in raw_tables:
                        md = _table_to_markdown(tbl)
                        if md:
                            tables_md.append(md)
                except Exception:
                    raw_tables = []

            combined_text = text.strip()
            if tables_md:
                combined_text = combined_text + "\n\n[EXTRACTED TABLES]\n" + "\n\n".join(tables_md)

            passed, reasons = _evaluate_quality_gate(text, image_coverage, raw_tables)
            img_bytes: bytes | None = None
            if not passed:
                pix = fitz_page.get_pixmap(dpi=200)
                img_bytes = pix.tobytes("png")

            pages.append(
                ExtractedPage(
                    page_number=i + 1,
                    text=combined_text,
                    passed_quality_gate=passed,
                    gate_reasons=reasons,
                    image_bytes=img_bytes,
                    extraction_method="pymupdf_pdfplumber",
                )
            )

    doc.close()
    return pages


def strip_repeated_headers_footers(page_texts: list[str]) -> str:
    """Remove top/bottom lines repeating across >= 60% of pages in multi-page exam papers."""
    if len(page_texts) < 3:
        return "\n\n".join(page_texts)

    edge_counts: Counter[str] = Counter()
    split_pages = [[ln for ln in p.splitlines()] for p in page_texts]
    for lines in split_pages:
        non_empty = [ln.strip() for ln in lines if ln.strip()]
        edges = set(non_empty[:2] + non_empty[-2:])
        for e in edges:
            edge_counts[e.lower()] += 1

    threshold = max(2, int(len(page_texts) * 0.6))
    repeated = {k for k, count in edge_counts.items() if count >= threshold}

    cleaned_pages: list[str] = []
    for lines in split_pages:
        kept = [ln for ln in lines if ln.strip().lower() not in repeated]
        cleaned_pages.append("\n".join(kept))
    return "\n\n".join(cleaned_pages)

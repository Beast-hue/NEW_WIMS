"""Pure-Python PDF 1.4 report exporter for warehouse inventory and transaction reports."""

from __future__ import annotations

from typing import Any


def _pdf_escape(text: str) -> str:
    """Escape special characters and coerce to WinAnsi/Latin-1 safe text."""
    safe = (
        str(text)
        .replace("\\", "\\\\")
        .replace("(", "\\(")
        .replace(")", "\\)")
        .replace("\r", " ")
        .replace("\n", " ")
    )
    return safe.encode("latin-1", errors="replace").decode("latin-1")


def _truncate(text: Any, max_len: int) -> str:
    s = str(text) if text is not None else ""
    if len(s) <= max_len:
        return s
    return s[: max(1, max_len - 3)] + "..."


class _PDFPageBuilder:
    """Helper that tracks vertical cursor and creates multi-page PDF content streams."""

    def __init__(self, page_width: int = 595, page_height: int = 842) -> None:
        self.page_width = page_width
        self.page_height = page_height
        self.margin_x = 40
        self.top_y = page_height - 46
        self.bottom_y = 48
        self.y = self.top_y
        self.pages: list[list[str]] = [[]]

    def _cur(self) -> list[str]:
        return self.pages[-1]

    def new_page(self) -> None:
        self.pages.append([])
        self.y = self.top_y

    def ensure_space(self, needed: float) -> None:
        if self.y - needed < self.bottom_y:
            self.new_page()

    def add_line(self, text: str, font: str = "F1", size: int = 10, leading: float = 14) -> None:
        self.ensure_space(leading)
        self._cur().append(
            f"BT /{font} {size} Tf {self.margin_x} {self.y:.1f} Td ({_pdf_escape(text)}) Tj ET"
        )
        self.y -= leading

    def add_rule(self, spacing_after: float = 8) -> None:
        self.ensure_space(spacing_after + 4)
        x2 = self.page_width - self.margin_x
        self._cur().append(f"0.75 w 0.82 0.85 0.90 RG {self.margin_x} {self.y:.1f} m {x2} {self.y:.1f} l S")
        self.y -= spacing_after

    def add_section_heading(self, title: str) -> None:
        self.ensure_space(28)
        self.y -= 6
        self._cur().append(
            f"BT /F2 12 Tf 0.11 0.30 0.85 rg {self.margin_x} {self.y:.1f} Td ({_pdf_escape(title)}) Tj 0 0 0 rg ET"
        )
        self.y -= 14
        self.add_rule(spacing_after=8)

    def add_table(self, headers: list[str], rows: list[list[Any]], col_widths: list[int]) -> None:
        if not headers:
            return
        row_height = 14
        self.ensure_space(row_height * 2)

        def draw_row(values: list[str], bold: bool = False) -> None:
            font = "F2" if bold else "F1"
            size = 8.5 if bold else 8
            x = float(self.margin_x)
            for idx, val in enumerate(values):
                width = col_widths[idx] if idx < len(col_widths) else 70
                max_chars = max(4, int(width / 4.8))
                cell = _truncate(val, max_chars)
                self._cur().append(
                    f"BT /{font} {size} Tf {x:.1f} {self.y:.1f} Td ({_pdf_escape(cell)}) Tj ET"
                )
                x += width
            self.y -= row_height

        draw_row(headers, bold=True)
        self.add_rule(spacing_after=6)

        if not rows:
            self.add_line("No records found for this period.", font="F1", size=8, leading=13)
            return

        for row in rows:
            if self.y - row_height < self.bottom_y:
                self.new_page()
                draw_row(headers, bold=True)
                self.add_rule(spacing_after=6)
            draw_row([str(v) if v is not None else "" for v in row], bold=False)

        self.y -= 6


def build_report_pdf(
    title: str,
    subtitle: str,
    metadata: list[tuple[str, str]],
    kpis: list[tuple[str, str]],
    sections: list[dict[str, Any]],
) -> bytes:
    """Build a valid multi-page PDF document from structured report data."""
    builder = _PDFPageBuilder()

    # Header
    builder._cur().append(
        f"BT /F2 16 Tf 0.06 0.09 0.16 rg {builder.margin_x} {builder.y:.1f} Td "
        f"({_pdf_escape(title)}) Tj 0 0 0 rg ET"
    )
    builder.y -= 18
    builder.add_line(subtitle, font="F1", size=10, leading=15)
    for label, val in metadata:
        builder.add_line(f"{label}: {val}", font="F1", size=9, leading=13)
    builder.add_rule(spacing_after=10)

    if kpis:
        builder.add_section_heading("Executive Summary")
        kpi_rows = [[label, val] for label, val in kpis]
        builder.add_table(["Metric", "Value"], kpi_rows, [280, 220])

    for section in sections:
        builder.add_section_heading(section["title"])
        headers = section.get("headers", [])
        rows = section.get("rows", [])
        widths = section.get("widths") or [max(60, int(515 / max(1, len(headers))))] * len(headers)
        builder.add_table(headers, rows, widths)

    # Add page numbers footer
    total_pages = len(builder.pages)
    for idx, ops in enumerate(builder.pages, start=1):
        footer = f"Warehouse Inventory Management System  |  Page {idx} of {total_pages}"
        ops.append(
            f"BT /F1 8 Tf 0.40 0.45 0.52 rg {builder.margin_x} 24 Td "
            f"({_pdf_escape(footer)}) Tj 0 0 0 rg ET"
        )

    # Assemble PDF objects
    # Object 1: Catalog, Object 2: Pages, Object 3: Helvetica, Object 4: Helvetica-Bold
    objects: list[bytes] = []
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    page_obj_start = 5
    page_refs = " ".join(f"{page_obj_start + i * 2} 0 R" for i in range(total_pages))
    objects.append(f"<< /Type /Pages /Kids [{page_refs}] /Count {total_pages} >>".encode("ascii"))
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>")

    for ops in builder.pages:
        content_stream = "\n".join(ops).encode("latin-1", errors="replace")
        page_obj_num = len(objects) + 1
        content_obj_num = page_obj_num + 1
        objects.append(
            (
                f"<< /Type /Page /Parent 2 0 R "
                f"/MediaBox [0 0 {builder.page_width} {builder.page_height}] "
                f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> "
                f"/Contents {content_obj_num} 0 R >>"
            ).encode("ascii")
        )
        objects.append(
            b"<< /Length "
            + str(len(content_stream)).encode("ascii")
            + b" >>\nstream\n"
            + content_stream
            + b"\nendstream"
        )

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: list[int] = [0]
    for obj_id, obj_body in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{obj_id} 0 obj\n".encode("ascii"))
        out.extend(obj_body)
        out.extend(b"\nendobj\n")

    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        out.extend(f"{offset:010d} 00000 n \n".encode("ascii"))

    out.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_pos}\n%%EOF\n"
        ).encode("ascii")
    )
    return bytes(out)

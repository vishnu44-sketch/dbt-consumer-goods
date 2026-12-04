"""Empty Excel template for a source: only the header row (the column names in table order)."""

from __future__ import annotations

import io

from openpyxl import Workbook
from openpyxl.styles import Font

XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def template_xlsx(source: dict) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = source["id"][:31]                 # Excel allows at most 31 characters
    names = [c["name"] for c in source["columns"]]
    ws.append(names)
    for cell, name in zip(ws[1], names):
        cell.font = Font(bold=True)
        ws.column_dimensions[cell.column_letter].width = max(12, len(name) + 4)
    ws.freeze_panes = "A2"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()

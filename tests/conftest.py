import pytest
from openpyxl import Workbook


@pytest.fixture
def make_xlsx(tmp_path):
    """make_xlsx([header, row, ...], name="f.xlsx", sheets=None) -> path"""
    def make(rows, name="data.xlsx", extra_sheets=None):
        wb = Workbook()
        ws = wb.active
        ws.title = "بيانات"
        for r in rows:
            ws.append(r)
        for title, srows in (extra_sheets or {}).items():
            s = wb.create_sheet(title)
            for r in srows:
                s.append(r)
        path = tmp_path / name
        wb.save(path)
        return path
    return make

"""Write appeals/codebook/court_cases.tsv from the court's case index spreadsheet.

The Vermont Judiciary provided the Environmental Division's case index on request in October 2026: every case
filed from 2010 through 2025, with its filing date, title, case type, closing date and how it closed. Run this
when the court sends a new copy:

    uv run --with openpyxl python scripts/court_index.py data/court-index/raw/case-index.xlsx
"""
import csv
from pathlib import Path
import re
import sys

import openpyxl

TARGET = Path(__file__).resolve().parents[1] / 'appeals' / 'codebook' / 'court_cases.tsv'
COLUMNS = ['docket', 'case_number', 'filed', 'closed', 'closure', 'case_type', 'case_subtype', 'title']
HEADER = """# The Vermont Superior Court, Environmental Division's case index: every case filed from 2010 through 2025.
# Provided by the Vermont Judiciary in October 2026 and written here by scripts/court_index.py.
# docket is the case number written as this project writes docket numbers; case_number is as the court wrote it.
"""


def docket(case_number):
    """The court's case number as this project writes docket numbers: 1-1-10 Vtec, 21-ENV-00012."""
    text = case_number.strip()
    if m := re.fullmatch(r'(\d+)-(\d+)-(\d+) Vtec', text):
        return f'{int(m[1])}-{int(m[2])}-{m[3]} Vtec'
    if m := re.fullmatch(r'(\d+)-ENV-(\d+)', text):
        return f'{int(m[1]):02d}-ENV-{int(m[2]):05d}'
    raise ValueError(f'unrecognized case number {case_number!r}')


def main(source):
    sheet = openpyxl.load_workbook(source, read_only=True).worksheets[0]
    rows = list(sheet.iter_rows(values_only=True))
    expected = ('File Date', 'Style', 'Case Type', 'Case Subtype', 'Case Number', 'S. Closure Date',
                'Statistical Closure')
    if rows[0] != expected:
        raise SystemExit(f'unexpected columns {rows[0]}; expected {expected}')
    out = []
    for filed, title, case_type, subtype, number, closed, closure in rows[1:]:
        out.append({'docket': docket(number), 'case_number': number.strip(), 'filed': filed.date().isoformat(),
                    'closed': closed.date().isoformat() if closed else '', 'closure': closure or '',
                    'case_type': case_type or '', 'case_subtype': subtype or '', 'title': (title or '').strip()})
    dockets = [r['docket'] for r in out]
    if len(set(dockets)) != len(dockets):
        raise SystemExit('the index lists a case number twice')
    out.sort(key=lambda r: (r['filed'], r['docket']))
    with TARGET.open('w', newline='') as f:
        f.write(HEADER)
        writer = csv.DictWriter(f, COLUMNS, delimiter='\t', lineterminator='\n')
        writer.writeheader()
        writer.writerows(out)
    print(f'wrote {len(out)} cases to {TARGET}')


if __name__ == '__main__':
    main(sys.argv[1])

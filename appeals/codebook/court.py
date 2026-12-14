"""The court's case index: when each case filed from 2010 through 2025 was filed and closed, and how it closed.

The Vermont Judiciary provided it in October 2026 (court_cases.tsv, written by scripts/court_index.py). It is the
court's own record, so its filing date is preferred to one read from the decisions. Its closing date is when the
court finished with the case, which can come after the first final decision, such as after an appeal to the
Supreme Court.
"""
import csv
import hashlib
from pathlib import Path

from appeals.graph.values import NOT_STATED

_FILE = Path(__file__).with_name('court_cases.tsv')
CASES = list(csv.DictReader((line for line in _FILE.open() if not line.startswith('#')), delimiter='\t'))
DIGEST = hashlib.sha256(_FILE.read_bytes()).hexdigest()[:16]
CLOSURE = {'Bench/Non Jury Trial': 'after a trial', 'Non Trial Disposition': 'without a trial'}
_BY_DOCKET = {case['docket']: case for case in CASES}


def court_filed(number):
    case = _BY_DOCKET.get(number)
    return case['filed'] if case else NOT_STATED


def court_closed(number):
    case = _BY_DOCKET.get(number)
    return case['closed'] if case and case['closed'] else NOT_STATED


def court_closure(number):
    case = _BY_DOCKET.get(number)
    return CLOSURE.get(case['closure'], NOT_STATED) if case else NOT_STATED

"""Layer 5: derived values, plain functions of settled fields.

Each function receives {input id: answer} and returns an answer. Their
source is what the dashboard shows, so keep them short and literal.
"""
import calendar
from datetime import date

from appeals.codebook import fields as F
from appeals.codebook import steps as L
from appeals.codebook import topics
from appeals.graph.nodes import Derive
from appeals.graph.values import (NOT_STATED, Boolean, Count, CountsBy, Day, Integer, OneOf, OrNotStated,
                                  Record, Text, YesNo)


HOUSING = ('yes', 'group or care housing')     # group and care housing counts; housing_use tells them apart


def in_scope(v):
    return (v['proceeding'] in L.MUNICIPAL_PERMIT
            and v['housing_use'] in HOUSING
            and v['physical_change'] not in ('authorize something already built', 'no physical change')
            and (v['units_effect'] in ('adds', 'replaces') or v['physical_change'] == 'create building lots'))


# The town's and the court's outcomes, compared without their conditions: "approved" only means the documents
# don't mention conditions, so a difference in conditions alone is not a different outcome.
TOWN_OUTCOME = {'approved': 'allowed', 'approved with conditions': 'allowed', 'approved in part': 'allowed in part',
                'denied': 'denied'}
COURT_OUTCOME = {'granted': 'allowed', 'granted with conditions': 'allowed', 'granted in part': 'allowed in part',
                 'denied': 'denied', 'sent back': 'sent back'}


def _direction(court, other):
    return 'more' if court > other else 'fewer' if court < other else 'same'


def units_vs_town(v):
    """The court's count against the town's when both are known, else what the documents state."""
    court, town = v['units_added_court_approved'], v['units_added_town_approved']
    if isinstance(court, int) and isinstance(town, int):
        return _direction(court, town)
    return v['units_vs_town_stated']


def units_vs_application(v):
    """The court's count against the part under appeal (else the application's) when both are known, else what the
    documents state."""
    court, under_appeal = v['units_added_court_approved'], v['units_added_under_appeal']
    baseline = under_appeal if isinstance(under_appeal, int) else v['units_added_proposed']
    if isinstance(court, int) and isinstance(baseline, int):
        return _direction(court, baseline)
    return v['units_vs_application_stated']


def court_changed_outcome(v):
    town, ended, result = v['town_decision'], v['how_ended'], v['court_result']
    if ended == 'decided on the merits':
        if town not in TOWN_OUTCOME or result not in COURT_OUTCOME:
            return NOT_STATED
        if TOWN_OUTCOME[town] == COURT_OUTCOME[result] and v['units_vs_town'] in ('same', NOT_STATED):
            return 'no'
        return 'yes'
    if ended in ('dismissed', 'withdrawn'):
        return 'no'                     # the town's decision stands
    return NOT_STATED


def unit_change(v):
    court = v['units_added_court_approved']
    under_appeal = v['units_added_under_appeal']
    baseline = under_appeal if under_appeal != NOT_STATED else v['units_added_proposed']
    def diff(a, b):
        return a - b if isinstance(a, int) and isinstance(b, int) else NOT_STATED
    return {'vs_town': diff(court, v['units_added_town_approved']), 'vs_application': diff(court, baseline),
            'direction_vs_town': v['units_vs_town'], 'direction_vs_application': v['units_vs_application']}


def date_range(value):
    """The first and last day a YYYY, YYYY-MM or YYYY-MM-DD date could mean, and whether it names one day."""
    if not isinstance(value, str) or value == NOT_STATED:
        return None
    match [int(p) for p in value.split('-')]:
        case [year, month, day]:
            return date(year, month, day), date(year, month, day), True
        case [year, month]:
            return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1]), False
        case [year]:
            return date(year, 1, 1), date(year, 12, 31), False


UNRELIABLE_AFTER_CLOSING = 182     # days: a written order can follow a ruling from the bench, but not by this long


def _side(earliest, latest):
    """One end of a duration: its earliest and latest possible day, each with the field it came from."""
    def part(bound):
        return (bound[0].isoformat(), bound[1]) if bound else (NOT_STATED, NOT_STATED)
    (early, early_from), (late, late_from) = part(earliest), part(latest)
    return {'earliest': early, 'latest': late, 'earliest_from': early_from, 'latest_from': late_from}


def duration(v):
    """Days from filing to the end of the case, as the shortest and longest the dates allow.

    Each end is a range of days it could fall on. The start:
    1. The filing date in the court's index, or else a filing date stated to the day.
    2. The town's decision, stated to the day. The appeal can't be filed before it, and the
       permit is in doubt from then on, so it stands in for the filing. It is not used when it
       falls after the latest day the appeal could have been filed.
    3. Otherwise from the earliest to the latest day the appeal could have been filed: a filing
       month or year, the earliest dated event and the docket number's month or year bound it
       from above, and the filing period, the docket number's period and a town decision known
       only to the month bound it from below.
    The end:
    1. The first final decision, over the days its date allows. A decision dated more than six
       months after the court's index closed the case cannot be the one that ended it, so the
       closing date is then only the latest the end could be.
    2. Without a final decision, from the latest order to the court's closing date.
    3. Otherwise no earlier than the latest order, with no latest day.
    The shortest duration runs from the latest start to the earliest end, and the longest from
    the earliest start to the latest end. A bound that is missing, or a shortest duration of no
    days, leaves that side open; a longest duration of no days leaves the duration unknown.
    """
    def day(name):
        known = date_range(v[name])
        return (known[0], name) if known and known[2] else None

    def first(name):
        known = date_range(v[name])
        return (known[0], name) if known else None

    def last(name):
        known = date_range(v[name])
        return (known[1], name) if known else None

    uppers = [b for b in map(last, ('filing_date', 'earliest_event', 'docket_filing')) if b]
    latest_filing = min(uppers, default=None)
    exact = day('court_filed') or day('filing_date')
    town = day('town_decision_date')
    if exact:
        start = (exact, exact)
    elif town and (latest_filing is None or town[0] <= latest_filing[0]):
        start = (town, town)
    elif latest_filing:
        lowers = [b for b in map(first, ('filing_date', 'docket_filing', 'town_decision_date'))
                  if b and b[0] <= latest_filing[0]]
        start = (max(lowers, default=None), latest_filing)
    else:
        start = None

    decision, closed, order = first('final_decision_date'), day('court_closed'), first('latest_order_date')
    if decision and closed and (decision[0] - closed[0]).days > UNRELIABLE_AFTER_CLOSING:
        end = (None, closed)
    elif decision:
        end = (decision, last('final_decision_date'))
    elif closed:
        end = (order if order and order[0] <= closed[0] else None, closed)
    elif order:
        end = (order, None)
    else:
        end = None

    def span(a, b):
        return (b[0] - a[0]).days if a and b else None

    shortest = span(start[1], end[0]) if start and end else None
    longest = span(start[0], end[1]) if start and end else None
    if longest is not None and longest <= 0:
        shortest = longest = None
    if shortest is not None and shortest <= 0:
        shortest = None
    kind = ('unknown' if shortest is None and longest is None else 'at most' if shortest is None
            else 'at least' if longest is None else 'exact' if shortest == longest else 'between')
    return {'kind': kind, 'days_min': NOT_STATED if shortest is None else shortest,
            'days_max': NOT_STATED if longest is None else longest,
            'start': _side(*start) if start else NOT_STATED, 'end': _side(*end) if end else NOT_STATED}


def end_date_vs_court(v):
    ours, court = date_range(v['final_decision_date']), date_range(v['court_closed'])
    if not (ours and court and ours[2] and court[2]):
        return NOT_STATED
    gap = (court[0] - ours[0]).days
    return 'same' if abs(gap) <= 7 else 'court later' if gap > 0 else 'court earlier'


def last_permission(v):
    result = v['court_result']
    court = {'granted': 'allowed', 'granted with conditions': 'allowed with conditions', 'granted in part': 'allowed in part',
             'denied': 'denied'}
    if result in court:
        return court[result]
    return {'approved': 'allowed', 'approved with conditions': 'allowed with conditions', 'denied': 'denied',
            'approved in part': 'allowed in part'}.get(v['town_decision'], NOT_STATED)


def appellant_mix(v):
    listed = v['appellants'] if isinstance(v['appellants'], list) else []
    lawyers = v['appellant_lawyers'] if isinstance(v['appellant_lawyers'], list) else []
    has_group = any(a.get('role') == 'group of neighbors' for a in listed)
    count = len(listed) if listed and v['appellants_named'] != 'no' and not has_group else NOT_STATED
    roles, representation = {}, {}
    for a in listed:
        role = 'neighbor' if a.get('role') in NEIGHBORS else a.get('role')
        roles[role] = roles.get(role, 0) + 1
    first = {}
    for entry in lawyers:                              # one entry per lawyer: count each appellant once
        first.setdefault(entry.get('appellant'), entry.get('representation'))
    for kind in first.values():
        representation[kind] = representation.get(kind, 0) + 1
    return {'count': count, 'roles': roles, 'representation': representation, 'representation_of': len(first)}


IN_SCOPE = Derive('in_scope', topics.SCOPE, label='In scope', type=Boolean(),
                  inputs=[F.proceeding, F.physical_change, F.housing_use, F.units_effect], fn=in_scope,
                  notes=["True only for an appeal of a municipal body's decision on an application for permission (alone or with other decisions in the docket), for housing, that adds or replaces dwelling units or creates building lots, and is neither after the fact nor without physical change.",
                         'Group and care housing (assisted living, nursing homes, dormitories, group homes) counts as housing, adding residents\' rooms or beds instead of units; housing_use marks it, so it can be left out.'])
COMPARISON_NOTES = ['Worked out from the unit counts when both are known; otherwise what the documents say directly '
                    '(the "as stated" comparison), such as a court upholding the town\'s approval without restating its '
                    'size; else "not stated".']
UNITS_VS_TOWN = Derive('units_vs_town', topics.UNITS, label='Units added vs the town\'s decision',
                       type=F.units_vs_town_stated.type, fn=units_vs_town, notes=COMPARISON_NOTES,
                       inputs=[F.units_added_court_approved, F.units_added_town_approved, F.units_vs_town_stated])
UNITS_VS_APPLICATION = Derive('units_vs_application', topics.UNITS, label='Units added vs the application',
                              type=F.units_vs_application_stated.type, fn=units_vs_application, notes=COMPARISON_NOTES,
                              inputs=[F.units_added_court_approved, F.units_added_under_appeal, F.units_added_proposed,
                                      F.units_vs_application_stated])
COURT_CHANGED_OUTCOME = Derive('court_changed_outcome', topics.COURT, label='Court ended somewhere different from the town', type=YesNo(not_stated=True),
                               inputs=[F.town_decision, F.how_ended, F.court_result, UNITS_VS_TOWN], fn=court_changed_outcome,
                               notes=['"no" when a dismissal or withdrawal leaves the town\'s decision standing; a settlement leaves it "not stated".',
                                      'Compares outcomes only (allowed, allowed in part, denied, sent back): a difference in conditions alone is not a change, since "approved" and "granted" only mean the documents don\'t mention conditions.'])
UNIT_CHANGE = Derive('unit_change', topics.UNITS, label='Change in units added',
                     type=Record(vs_town=Integer(), vs_application=Integer(), direction_vs_town=UNITS_VS_TOWN.type,
                                 direction_vs_application=UNITS_VS_APPLICATION.type),
                     inputs=[F.units_added_court_approved, F.units_added_town_approved, F.units_added_proposed,
                             F.units_added_under_appeal, UNITS_VS_TOWN, UNITS_VS_APPLICATION], fn=unit_change,
                     notes=['Measured two ways: against what the town approved (vs_town) and against what the application proposed, or the part under appeal (vs_application). Positive means the court allowed more units.',
                            'The directions are units_vs_town and units_vs_application.'])
SIDE = Record(earliest=Day(), latest=Day(), earliest_from=Text(), latest_from=Text())
DURATION = Derive('duration', topics.COURT, label='Duration in days',
                  type=Record(kind=OneOf({'exact': 'Both ends are known to the day.',
                                          'between': 'The dates allow a range: the case lasted at least the shorter '
                                                     'and at most the longer number of days.',
                                          'at least': 'The end is not known, so the case lasted at least this long.',
                                          'at most': 'Only the longest the case could have lasted is known.',
                                          'unknown': 'An end is missing, or the dates contradict each other.'},
                                         not_stated=False),
                              days_min=Count(), days_max=Count(),
                              start=OrNotStated(SIDE), end=OrNotStated(SIDE)),
                  inputs=[F.court_filed, F.filing_date, F.earliest_event, F.docket_filing, F.town_decision_date,
                          F.final_decision_date, F.court_closed, F.latest_order_date],
                  fn=duration,
                  notes=['Every duration is a range from days_min to days_max, equal when it is exact. To summarize many appeals, compute the median twice: once from every days_min and once from every days_max, counting a missing days_max as longer than any other. Report both, or say that a finding holds at both ends. Leaving out the durations that are not exact leaves out the longer cases.',
                         "In SQL, over the appeals whose duration_kind isn't 'unknown': median(coalesce(duration_days_min, 0)) for the shorter end, and quantile_disc(coalesce(duration_days_max, 1000000), 0.5) for the longer, where 1000000 means more than half have no known longest duration. A plain median(duration_days_max) skips the appeals with no end found and so understates; a plain median(duration_days_min) skips the one kind with no shortest.",
                         "It starts at the filing date in the court's index when there is one (cases filed from 2010 through 2025), and ends at the first final decision. The court's closing date is used only as the latest the end could be, so time spent on an appeal to the Supreme Court is never counted. start and end give each end's earliest and latest possible day, and the field each came from.",
                         "A first final decision dated more than six months after the court's index closed the case cannot be the decision that ended it, so the duration is then at most the time to the closing date.",
                         'The end is never extended to today.',
                         "Without a filing date stated to the day, the duration starts at the town's decision when that is dated to the day (start.earliest_from is town_decision_date). It lengthens the duration by the days until the appeal was filed, usually under 30, the appeal period. It is used even when the appeal was dismissed as untimely, since the permit was in doubt from the town's decision; filter on dismissal_basis to leave those out."])
END_DATE_VS_COURT = Derive('end_date_vs_court', topics.COURT, label='First final decision vs the court\'s closing date',
                          type=OneOf({'same': 'The court closed the case within a week of the first final decision.',
                                      'court later': 'The court closed the case more than a week after the first '
                                                     'final decision, usually because the case went on, such as to '
                                                     'the Supreme Court and back.',
                                      'court earlier': 'The court closed the case more than a week before the date of '
                                                       'the first final decision: usually the judge ruled from the '
                                                       'bench at trial and signed the judgment order later. Otherwise '
                                                       'the decision date may be wrong.'}, not_stated=True),
                          inputs=[F.final_decision_date, F.court_closed], fn=end_date_vs_court,
                          notes=['"not stated" when either date is missing or not known to the day. The court\'s '
                                 'index covers cases filed from 2010 through 2025.'])
LAST_PERMISSION = Derive('last_permission', topics.COURT, label='Last observed permission',
                         type=OneOf({'allowed': 'The project may go ahead as proposed.',
                                     'allowed with conditions': 'The project may go ahead with conditions.',
                                     'allowed in part': 'Part of the project may go ahead.',
                                     'denied': 'The project may not go ahead.'}),
                         inputs=[F.court_result, F.town_decision], fn=last_permission,
                         notes=["The court's result when it decided on the merits, otherwise the town's decision. It is not whether the appeal succeeded, and not whether anything was built."])
NEIGHBORS = ('individual neighbor', 'group of neighbors')
ROLE_MIX = {'neighbor': 'An individual neighbor or a group of neighbors.',
            **{k: v for k, v in L.ROLE.options.items() if k not in NEIGHBORS}}
APPELLANT_MIX = Derive('appellant_mix', topics.APPELLANTS, label='Appellant mix',
                       type=Record(count=Count(), roles=CountsBy(ROLE_MIX),
                                   representation=CountsBy(L.REPRESENTATION_KIND.options), representation_of=Count()),
                       inputs=[F.appellants_named, F.appellants, F.appellant_lawyers], fn=appellant_mix,
                       notes=['Groups of neighbors fold into "neighbor". The count is "not stated" when the documents don\'t name every appellant or when any appellant is a group of neighbors.',
                              'Representation is asked for the first 10 appellants only: representation_of says how many appellants the representation counts cover.'])


def judgment_central(v):
    levels = v['judgment_grounds']
    if levels == NOT_STATED:
        return NOT_STATED
    return 'yes' if 'decided, disputed' in levels.values() else 'no'


JUDGMENT_CENTRAL = Derive('judgment_central', topics.GROUNDS, label='A judgment standard was central',
                          type=YesNo(not_stated=True), inputs=[F.judgment_grounds], fn=judgment_central,
                          notes=['Central: a party contested whether the project meets a judgment standard, and the court ruled on '
                                 'it, in an interim or final decision. Any one kind of standard is enough.',
                                 'When the documents don\'t say what the appellant argued, "other questions only" can still be '
                                 'known (an appeal dismissed as untimely, say); otherwise it is "not stated".'])


def judgment_at_issue(v):
    levels = v['judgment_grounds']
    if levels == NOT_STATED:
        return NOT_STATED
    return 'yes' if any(level not in ('not at issue', NOT_STATED) for level in levels.values()) else 'no'


JUDGMENT_AT_ISSUE = Derive('judgment_at_issue', topics.GROUNDS, label='A judgment standard was at issue',
                           type=YesNo(not_stated=True), inputs=[F.judgment_grounds], fn=judgment_at_issue,
                           notes=['At issue: any kind of judgment standard got past "not at issue", including one only raised or set '
                                  'aside. Broader than central (judgment_central).'])


REACHED = {'yes, decided': 'decided', 'yes, not decided': 'not decided'}


def _subjective_by_topic(v):
    """Per topic: "decided", "not decided" or "none". None when the arguments are not known."""
    answers = v['subjective_arguments']
    if not isinstance(answers, dict):
        return None
    return {key: REACHED.get(a, 'none') for key, a in answers.items() if a not in (None, NOT_STATED)} or None


def discretion_at_issue(v):
    topics_ = _subjective_by_topic(v)
    if topics_ is None:
        return NOT_STATED
    return 'yes' if any(t != 'none' for t in topics_.values()) else 'no'


def discretion_decided(v):
    topics_ = _subjective_by_topic(v)
    if topics_ is None:
        return NOT_STATED
    return 'yes' if 'decided' in topics_.values() else 'no'


DISCRETION_AT_ISSUE = Derive('discretion_at_issue', topics.GROUNDS, label='A subjective argument was made',
                             type=YesNo(not_stated=True), inputs=[F.subjective_arguments], fn=discretion_at_issue,
                             notes=['Any topic in subjective_arguments with such an argument, whether or not the court '
                                    'ruled on it.'])
DISCRETION_DECIDED = Derive('discretion_decided', topics.GROUNDS, label='A subjective argument was decided',
                            type=YesNo(not_stated=True), inputs=[F.subjective_arguments], fn=discretion_decided,
                            notes=['Any topic in subjective_arguments where the court ruled on such an argument.'])


def what_was_central(v):
    judgment, other = v['judgment_grounds'], v['other_questions']
    if judgment != NOT_STATED and 'decided, disputed' in judgment.values():
        return 'a judgment standard'
    if other != NOT_STATED and 'decided, disputed' in other.values():
        return 'other questions only'
    return NOT_STATED if judgment == NOT_STATED else 'nothing'


WHAT_WAS_CENTRAL = Derive('what_was_central', topics.GROUNDS, label='What was central',
                          type=OneOf({'a judgment standard': 'At least one judgment standard was disputed and decided (judgment_central yes); '
                                               'other questions may have been too.',
                                      'other questions only': 'No judgment standard was central, but at least one other question '
                                                '(other_questions) was disputed and decided.',
                                      'nothing': 'Nothing was disputed and decided, such as an unopposed dismissal or a docket still '
                                   'pending.'}, not_stated=True),
                          inputs=[F.judgment_grounds, F.other_questions], fn=what_was_central,
                          notes=['For "other questions only", which ones were central is in other_questions.',
                                 'When the documents don\'t say what the appellant argued, "other questions only" can still be '
                                 'known (an appeal dismissed as untimely, say); otherwise it is "not stated".'])

ALL = [IN_SCOPE, UNITS_VS_TOWN, UNITS_VS_APPLICATION, COURT_CHANGED_OUTCOME, UNIT_CHANGE, DURATION, END_DATE_VS_COURT,
       LAST_PERMISSION, APPELLANT_MIX, JUDGMENT_CENTRAL, JUDGMENT_AT_ISSUE, WHAT_WAS_CENTRAL,
       DISCRETION_AT_ISSUE, DISCRETION_DECIDED]

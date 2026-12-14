"""Layer 3: the Base and the reasoning steps, in the order they run.

Each step asks for one detail, with its evidence, and must reply with JSON of
its `returns` type; malformed replies are sent back for correction. Details
that depend on each other run as a chain: each step names the step it follows
(`after`), keeps the exchanges along that line in context, and runs only if
earlier answers call for it (`only_if`). Steps are numbered by chain, in the
order the chains run, and lettered by their order within a chain.

A placeholder such as {A1} is filled with that question and the scan's answer. The Base states every scan
answer as a claim; a step states again, through its placeholders, the claims it checks, before its question.

Prompts are written as paragraphs (`_paragraphs`), each one line of text, with a blank line between them and no
line breaks inside. What each answer option means is not repeated here: it follows every question, with the
reply's schema (endpoints.answer_instructions).
"""
import re

from appeals.codebook import gates as G
from appeals.codebook import towns
from appeals.codebook import topics
from appeals.codebook.questions import (FURTHEST, GROUP_NAMES, GROUPS, JUDGMENT, LEVELS, NOT_STATED, OTHER_KINDS,
                                       OTHER_LEVELS, OTHER_NAMES, K1, T1, G2, G3, G4, G5, C1, C3, C4, C5, S1, S2, S3,
                                       S4, U4, U5)
from appeals.graph.expr import If, T
from appeals.graph.expr import StepAnswer as A
from appeals.graph.nodes import Base, Step
from appeals.graph.values import Count, DateValue, KnownName, ListOf, Name, OneOf, Quoted, Record, Text, YesNo


def _paragraphs(*paragraphs):
    return '\n\n'.join(paragraphs)


base = Base('base', None, framing=_paragraphs(
    'You are reading every published decision in one docket of the Vermont Superior Court, Environmental Division. '
    'The decisions follow, in posting order, each marked <document n="…"> with its pages marked <page n="…">. Answer '
    'only about this docket. A decision may also cover other dockets; use only what it says about this one.',
    'Answer only what each question asks, briefly. Quote exactly: copy a short continuous passage from the text, and '
    'cite its document and page numbers. When the documents do not establish an answer, the answer is "not stated". '
    '"Not stated" is never the same as "no". Never infer an outcome from a ruling on a motion.'))

QUOTE_IT = 'Answer from the documents, with a quote.'
CONFIRM = 'Confirm or refute it from the documents: refuting it is a normal answer when the documents don\'t bear it out.'


def _choice(question):
    return Quoted(OneOf(question.options, not_stated=True))


def _yes_none():
    """A yes/no question whose "no" can rest on the documents showing nothing: "none found" needs no quote."""
    return Quoted(YesNo(not_stated=True), none_found=True)


def _slug(key):
    return re.sub(r'\W+', '_', key).strip('_')


def _bucket(probability):
    """Which prompt a flagged item gets: how sure the scan was that it is "yes"."""
    return If(probability >= T.sure, 'scan fairly confident', 'scan uncertain')


def _variants(claim, question):
    return {
        'scan fairly confident': _paragraphs(f'The scan was fairly confident that {claim}. {CONFIRM}',
                                             f'{question} {QUOTE_IT}'),
        'scan uncertain': _paragraphs(f'The scan was uncertain whether {claim}. Decide from the documents.',
                                      f'{question} {QUOTE_IT}')}


# ---- Scope: one chain, halting as soon as the docket is out ------------------------------

MUNICIPAL_PERMIT = ['municipal permit application', 'several, including a municipal permit application']
# A step that can't tell ("not stated") doesn't end the chain: the scope fields then keep the scan's answer.

# Every docket that proceeds is checked, however sure the scan was: the answer key found confident scans that were
# out of scope, such as an Act 250 docket decided with the town's appeal of the same project.
L1a = Step('L1a', topics.SCOPE, title='Scope: kind of proceeding',
    prompt=_paragraphs(
        'First, check that this docket is in the study: an appeal of a municipal decision on an application for new '
        'housing. This question and the ones after it check that.',
        '{S1}', QUOTE_IT),
    returns=Record(proceeding=_choice(S1)), halt_unless=A('L1a', 'proceeding').in_([*MUNICIPAL_PERMIT, NOT_STATED]))

# Answer scope for the permission under appeal, not the project as a whole: judged by the whole project, a
# follow-up approval, an after-the-fact approval or an amendment passes scope wrongly.
THIS_PERMISSION = ('Answer for what the permission under appeal itself allows, beyond what was already approved or '
                   'built. An approval that carries out an earlier permit\'s condition, such as a landscaping plan, '
                   'allows only what it adds. Moving a lot line or adjusting boundaries without creating a new '
                   'building lot is "no physical change", not "create building lots". An approval of work already '
                   'done is "authorize something already built".')
L1b = Step('L1b', topics.SCOPE, title='Scope: physical change', after=L1a,
    prompt=_paragraphs('{S2}', THIS_PERMISSION, QUOTE_IT),
    returns=Record(change=_choice(S2)),
    halt_unless=~A('L1b', 'change').in_(['authorize something already built', 'no physical change']))

L1c = Step('L1c', topics.SCOPE, title='Scope: housing use', after=L1b,
    prompt=_paragraphs('{S3}', QUOTE_IT),
    returns=Record(housing=_choice(S3)), halt_unless=A('L1c', 'housing').in_(['yes', 'group or care housing', NOT_STATED]))

L1d = Step('L1d', topics.SCOPE, title='Scope: dwelling units', after=L1c,
    prompt=_paragraphs('{S4}', 'Answer for the dwelling units the permission under appeal itself allows, beyond '
                               'those that exist or an earlier permit approved. Houses this permission approves are '
                               'added even if purchasers will build them. A subdivision adds none only when its houses '
                               'need permits of their own, even if the decision expects houses on its lots.', QUOTE_IT),
    returns=Record(units=_choice(S4)),
    halt_unless=A('L1d', 'units').in_(['adds', 'replaces', NOT_STATED]) | A('L1b', 'change').is_('create building lots'))


# ---- A · Filing date ---------------------------------------------------------------------

L2a = Step('L2a', topics.FILING, title='Filing date',
    prompt=_paragraphs(
        '{F1}',
        'Give the date this appeal was filed with the Environmental Court (the notice of appeal), as precisely as a '
        'document states it: YYYY-MM-DD, YYYY-MM or YYYY. Use only a date a document gives for the filing; never infer '
        'it from the docket number or from other events. If no document states it, answer "not stated".'),
    returns=Record(filing_date=Quoted(DateValue())))

L2b = Step('L2b', topics.FILING, title='Earliest dated event', after=L2a,
    only_if=A('L2a', 'filing_date').in_([NOT_STATED, None]),
    prompt='No filing date is stated. Give the date of the earliest dated event in the documents that shows this '
           'appeal already existed, such as a motion, conference, hearing or order in this docket, as precisely as '
           'stated. The municipal decision under appeal does not count, since it came before the appeal. Never use the '
           'docket number.',
    returns=Record(earliest_event=Quoted(DateValue())))


# ---- B · The town's decision, then the kinds of permission at issue ----------------------

L3a = Step('L3a', topics.TOWN, title='Town\'s decision',
    prompt=_paragraphs('{T1}', QUOTE_IT),
    returns=Record(decision=_choice(T1)))

L3b = Step('L3b', topics.TOWN, title='Date of the town\'s decision', after=L3a,
    prompt='Give the date of that municipal decision, the one appealed in this docket, as precisely as stated '
           '(YYYY-MM-DD, YYYY-MM or YYYY), with a quote. When the documents give both the date the body voted and the '
           'date it issued its written decision, give the written decision\'s date. If no document dates it, answer '
           '"not stated".',
    returns=Record(decision_date=Quoted(DateValue())))

TOWN = KnownName(towns.NAMES, 'Vermont towns and cities', suggest=towns.suggest)
SHARED_NAMES = '; '.join(f'"{n} City" or "{n} Town"' for n in towns.SHARED)

L3c = Step('L3c', topics.TOWN, title='Town and place', after=L3b,
    prompt=_paragraphs(
        'In which Vermont town or city is the project at issue located? Give its name as the State of Vermont writes '
        f'it, such as "St. Johnsbury". Where a city and a town share a name, say which: {SHARED_NAMES}. Where the '
        'documents name a place that is now its own town or city, use that name even if it was part of another '
        'when the decision was made, such as "Essex Junction" (a village of Essex until 2022).',
        'If the documents name a village or other named area within that town or city where the project is, such as '
        'Quechee in Hartford, give it as the place; otherwise the place is "not stated".',
        'Answer both from the documents, each with a quote.'),
    returns=Record(town=Quoted(TOWN), place=Quoted(Name())))

# The step's own wording of a kind, where the scan's wording leans on the rest of its list.
KIND_WORDING = {
    'variance': 'a statutory variance (not a waiver of a dimensional requirement)',
    'other': 'another kind of permission (not subdivision, site plan, planned unit development or master plan, '
             'conditional use, variance, or zoning or building permit approval)',
}
KINDS = {key: Step(f'L3_{_slug(key)}', topics.KINDS, title=f'Permission: {key}',
    set_item=(K1, key), short_title=key,
    only_if=K1.p(key) >= T.check, choose=_bucket(K1.p(key)),
    variants=_variants(f'{KIND_WORDING.get(key, meaning)} is at issue in this appeal',
                       f'Is {KIND_WORDING.get(key, meaning)} part of the municipal decision being appealed?'),
    returns=Record(at_issue=_yes_none()))
    for key, meaning in K1.items.items()}


# ---- B · Appellants, then who represented them -----------------------------------------------

ROLES = {'applicant or owner': 'The applicant or property owner seeking permission.',
         'individual neighbor': 'A neighbor or nearby owner or resident.',
         'group of neighbors': 'A named group of neighbors (counted as neighbors).',
         'other organization': 'An organization that is not a group of neighbors.',
         'municipality': 'The town or one of its bodies.',
         'state agency': 'A state agency.',
         'other': 'Someone else.'}
REPRESENTATION = {'represented by a lawyer': 'An attorney appeared for them at some point in this docket.',
                  'self-represented': 'The documents say they represented themselves.'}
ROLE = OneOf(ROLES)
REPRESENTATION_KIND = OneOf(REPRESENTATION)
APPELLANT = Record(name=Name(), role=ROLE)
LAWYER = Record(name=Name(), firm=Name())
APPELLANT_LAWYER = Record(appellant=Name(), representation=REPRESENTATION_KIND, lawyer=Name(), firm=Name())

L4a = Step('L4a', topics.APPELLANTS, title='Appellants',
    prompt=_paragraphs(
        '{A1}',
        'List every appellant in this docket: whoever brought this appeal or a cross-appeal, not every party. One entry '
        'per named person or organization (a couple is two entries). Give each one\'s name and who they are, with a '
        'quote.'),
    returns=Record(appellants=ListOf(Quoted(APPELLANT))))

L4b = Step('L4b', topics.APPELLANTS, title='Each appellant\'s lawyers', after=L4a,
    for_each=(L4a, 'appellants'), item='{name} ({role})', limit=10,
    prompt=_paragraphs(
        'Was {item} represented by a lawyer at any point in this docket? Only an attorney counts: a spokesperson, '
        'neighbor or anyone else who is not a lawyer speaking for them does not. Answer "self-represented" only when '
        'the documents say they represented themselves, and "not stated" when the documents don\'t say.',
        'If a lawyer represented them, list every lawyer who appeared for them, with the law firm when stated '
        '(otherwise "not stated"), and quote the passage that shows it.'),
    returns=Record(representation=Quoted(REPRESENTATION_KIND), lawyers=ListOf(LAWYER)))


# ---- D, E · How the docket ended, then when (before the counts: the court's count needs the result) ----------------------------

L5a = Step('L5a', topics.COURT, title='A final decision', when=G.final,
    prompt=_paragraphs(
        '{C2}',
        'Is there a decision of the Environmental Court that leaves nothing pending in this docket: a final judgment, '
        'dismissal, approved settlement or withdrawal? Partial rulings do not count. A decision on the merits that '
        'decides every issue counts even if it asks the parties to submit a judgment order. So does a remand to the '
        'municipal panel that the court enters as its judgment, or says completes its proceedings, even if the town '
        'must act again or other matters wait on the remand. If there is, quote the '
        'concluding passage of the first such decision; later post-judgment proceedings do not change which decision '
        'was first. The decision can also be shown by a later document that recounts it, such as a Supreme Court order '
        'describing this court\'s decision after a hearing on the merits; then quote that account.'),
    returns=Record(final=_yes_none()))

FINAL = A('L5a', 'final').is_('yes')
FOR_THAT_DECISION = 'Answer for the decision you identified as the first to leave nothing pending, with a quote.'

L5b = Step('L5b', topics.COURT, title='How the docket ended', when=G.final, after=L5a, only_if=FINAL,
    prompt=_paragraphs('{C3}', FOR_THAT_DECISION),
    returns=Record(ended=_choice(C3)))

L5c = Step('L5c', topics.COURT, title='What the court did', when=G.final, after=L5b,
    only_if=A('L5b', 'ended').is_('decided on the merits'),
    prompt=_paragraphs('{C4}', FOR_THAT_DECISION),
    returns=Record(result=_choice(C4)))

L5d = Step('L5d', topics.COURT, title='Dismissal basis', when=G.final, after=L5b,
    only_if=A('L5b', 'ended').is_('dismissed'),
    prompt=_paragraphs('{C5}', FOR_THAT_DECISION),
    returns=Record(dismissal_basis=_choice(C5)))


# ---- … the end date, in the same chain --------------------------------------------------------------------

L5e = Step('L5e', topics.COURT, title='Date of the final decision', after=L5a, only_if=FINAL,
    prompt='Give the date of the decision you identified as the first that left nothing pending in this docket, as '
           'precisely as stated (YYYY-MM-DD, YYYY-MM or YYYY), with a quote.',
    returns=Record(final_decision_date=Quoted(DateValue())))

# The first final decision ends the case for timing and outcome; this marks dockets where a later decision of the
# court (after a Supreme Court remand, or on reconsideration) changed the outcome, so they can be found.
L5g = Step('L5g', topics.COURT, title='Outcome changed later', after=L5a, only_if=FINAL,
    prompt='After that first decision, do the documents include a later decision of the Environmental Court in this '
           'docket, such as one after a Supreme Court remand or on reconsideration, that changed what the court '
           'decided? If so, quote the passage that shows the change.',
    returns=Record(changed=_yes_none()))

L5f = Step('L5f', topics.COURT, title='Date of the latest order', after=L5a, only_if=~FINAL,
    prompt='No decision appears to end this docket. Give the date of the latest dated order or decision in the '
           'documents, as precisely as stated (YYYY-MM-DD, YYYY-MM or YYYY), with a quote.',
    returns=Record(latest_order_date=Quoted(DateValue())))


# ---- A, B, F · Dwelling units added, one count at a time --------------------------------------

# What to count, said as what it is: otherwise the step follows any number a decision states, such as the houses
# a subdivision is expected to bring, or a property's total.
UNITS_ADDED = '\n'.join([
    'Count only new dwelling units.',
    '- A unit is new if it does not exist yet and no earlier permit approved it.',
    '- A unit that replaces a removed unit counts as one new unit.',
    '- If the permission only creates lots, the answer is 0, even if houses are planned on the lots or one already '
    'stands on the land.',
    '- One house, dwelling or apartment named without a number counts as 1.',
    '- If the documents give the project\'s size, such as "a 40-unit apartment building", use that number, unless '
    'they say some of those units already exist or were approved earlier.',
    '- If the documents say some units already exist or were approved earlier, but don\'t say how many are new, '
    'answer "not stated".',
    '- Don\'t work out units from lots or bedrooms.'])

# What "only part" means: some units, lots or phases are outside the appeal. An appeal of some conditions or issues
# is about the whole application, so the counts that follow cover all of it.
PART_DEFINED = '\n'.join([
    '- Answer "yes" only if the appeal leaves some of the application\'s units, lots or phases out, so the '
    'municipality\'s decision on those stands.',
    '- Answer "no" if the appeal is about the whole application. This includes an appeal of only some conditions, '
    'issues or variances, or of a procedural step.',
    '- If the municipality decided on several phases, or on a master plan and a phase, and the appeal disputes only '
    'some of them, answer "yes".',
    '- If the application was only for one phase of a larger project, that phase is the whole application.'])

L6a = Step('L6a', topics.UNITS, title='Units added: proposed', when=G.counts,
    prompt=_paragraphs('{U1}', 'How many new dwelling units would the project add, as the application proposed it?',
                       UNITS_ADDED),
    returns=Record(proposed=Quoted(Count())))

L6b = Step('L6b', topics.UNITS, title='Appeal covers only part', when=G.counts, after=L6a,
    prompt=_paragraphs('{U2}', PART_DEFINED, QUOTE_IT),
    returns=Record(partial=_yes_none()))

L6c = Step('L6c', topics.UNITS, title='Units added: under appeal', when=G.counts, after=L6b,
    only_if=A('L6b', 'partial').is_('yes'),
    prompt=_paragraphs('How many new dwelling units are in the part of the project under appeal?', UNITS_ADDED),
    returns=Record(under_appeal=Quoted(Count())))

L6d = Step('L6d', topics.UNITS, title='New housing lots', when=G.counts, after=L6a,
    prompt=_paragraphs('{U3}', 'How many new building lots for housing would the application create? Count only new '
                               'lots, not the parcel being divided, and not a remainder lot that keeps an existing '
                               'home. An existing lot released from a restriction, such as open space, so it can '
                               'become a house lot counts as a new lot. When the documents show the project creates '
                               'no lots, such as a building on an '
                               'existing lot, the answer is 0, with a quote showing what the project is; "not stated" '
                               'is for when they don\'t let you tell.'),
    returns=Record(lots=Quoted(Count())))

# The town's and the court's counts are compared (unit_change), so both count the same thing: a denial approved no units,
# and when only part of the project is appealed, both count that part.
PART_ONLY = 'When only part of the project is under appeal, count only that part.'

L6e = Step('L6e', topics.UNITS, title='Units added: town approved', when=G.counts, after=L6c,
    prompt=_paragraphs('How many new dwelling units did the municipal decision under appeal approve? If it denied the '
                       'application, the answer is 0, with a quote of the denial, for group or care housing too. '
                       f'{PART_ONLY}', UNITS_ADDED),
    returns=Record(town_approved=Quoted(Count())))

# The scan's two comparisons of the court's result belong with the court's count, not the town's.
L6f = Step('L6f', topics.UNITS, title='Units added: court approved', when=G.counts, after=L6e,
    only_if=A('L5c', 'result').in_(['granted', 'granted with conditions', 'granted in part', 'denied']),
    prompt=_paragraphs('{U4}', '{U5}', 'How many new dwelling units did the court\'s decision ending this docket '
                                       'approve? If the court denied the application, the answer is 0, with a quote of '
                                       f'the denial, for group or care housing too. {PART_ONLY}', UNITS_ADDED),
    returns=Record(court_approved=Quoted(Count())))

# The comparisons are worked out from the counts when both are known (fields.py). This step covers the dockets
# where a count is missing, such as a court upholding the town's approval without restating its size.
COMPARE_UNITS = ('Answer "same" when a passage shows the court approved the project at the size {what}, such as '
                 'affirming the town\'s approval or granting the application as submitted. Answer "more" or "fewer" '
                 'when a passage shows the court\'s result changed the number of new dwelling units. Otherwise answer '
                 '"not stated".')
L6g = Step('L6g', topics.UNITS, title='Units added: court against town and application', when=G.counts, after=L6f,
    only_if=A('L5c', 'result').in_(['granted', 'granted with conditions', 'granted in part', 'denied']),
    prompt=_paragraphs('Compare the number of new dwelling units under the court\'s decision ending this docket with '
                       'the municipal decision and with the application, each with a quote.',
                       'Against the municipal decision: ' + COMPARE_UNITS.format(what='the municipality approved'),
                       'Against the application: ' + COMPARE_UNITS.format(what='the application proposed'),
                       PART_ONLY),
    returns=Record(vs_town=_choice(U4), vs_application=_choice(U5)))


# ---- C · Grounds: arguments stated, challenged conditions, each judgment standard, each other question ----

# The project owner's rulings: arguments only about procedure don't count; a general compliance
# question does. L7a's "no" with no standard at issue gives "not stated" (fields.NO_ARGUMENTS).
ARGUMENTS_MEANING = ('Count only arguments about the municipal decision itself: why it should be upheld, reversed or '
                     'changed, including such arguments made on a motion for summary judgment. Arguments only about '
                     'the procedure of this court appeal, such as reinstating a dismissed appeal, the deadline for '
                     'filing this appeal, standing or jurisdiction, do not count. Arguments that the municipality\'s '
                     'process was defective do count, such as a deemed approval because it decided late, or inadequate '
                     'findings: they ask the court to change the decision. A Statement of Questions that asks only whether the project complies with the bylaw counts: '
                     'it argues against the decision, though it disputes no standard in particular.')

L7a = Step('L7a', topics.GROUNDS, title='Arguments stated', when=G.grounds,
    prompt=_paragraphs('{G1}', ARGUMENTS_MEANING, QUOTE_IT),
    returns=Record(stated=Quoted(YesNo(not_stated=False), none_found=True)))

# The follow-ups on conditions and judgment standards run on the scan's flags, not on L7a: a single wrong "no" there
# used to skip them all. Whether arguments were stated is settled in the fields (fields.NO_ARGUMENTS).

# Challenged conditions, one question at a time: whether, which, then who and what the court did for each.
L7b = Step('L7b', topics.GROUNDS, title='Condition challenged', when=G.grounds, after=L7a,
    only_if=G4.p('yes') >= T.check,
    prompt=_paragraphs('{G4}', QUOTE_IT),
    returns=Record(challenged=Quoted(YesNo(not_stated=False), none_found=True)))

L7c = Step('L7c', topics.GROUNDS, title='Which conditions', when=G.grounds, after=L7b,
    only_if=A('L7b', 'challenged').is_('yes'),
    prompt='List each condition attached to the permit that a party challenged (or asked the court to add, change or '
           'remove), as you described. For each, say in a few words what the condition requires, such as "a '
           'recreational easement to the town" or "no more than two building permits a year", with a quote showing the '
           'challenge.',
    returns=Record(conditions=ListOf(Quoted(Text(), quote_required=True))))

CHALLENGERS = {'applicant or owner': 'The applicant or property owner.',
               'neighbor or other appellant': 'A neighbor, a group of neighbors, or another party opposing the project.',
               'municipality': 'The town or one of its bodies.',
               'other': 'Someone else.'}
L7d = Step('L7d', topics.GROUNDS, title='Who challenged each condition', when=G.grounds, after=L7c,
    for_each=(L7c, 'conditions'), limit=5,
    prompt=f'Who challenged this condition: {{item}}? {QUOTE_IT}',
    returns=Record(challenged_by=Quoted(OneOf(CHALLENGERS))))

OUTCOMES = {'upheld': 'The court kept the condition as it was.',
            'struck': 'The court removed the condition.',
            'changed': 'The court changed the condition.',
            'added': 'The court added the condition a party asked for.',
            'refused': 'The court refused to add the condition a party asked for.',
            'not decided': 'The documents show no ruling on it.'}
L7e = Step('L7e', topics.GROUNDS, title='What the court did with each condition', when=G.grounds, after=L7c,
    for_each=(L7c, 'conditions'), limit=5,
    prompt=f'What did the court do with this condition: {{item}}? {QUOTE_IT}',
    returns=Record(outcome=Quoted(OneOf(OUTCOMES))))

# Each kind of judgment standard the scan flags: a chain of up to three calls, independent of the other kinds.
# How far it got comes first; the result only for a decided level; whether the dispute was about a condition
# only for "decided, disputed". A skipped result is "not decided" and a skipped condition "no" (see fields.py).
RESULTS = {'met': 'The court found the project meets the standard.',
           'met with conditions': 'Met, and the permit carries a condition aimed at this standard.',
           'partly met': 'Granted in part and denied in part, such as for some lots and not others.',
           'not met': 'The court found the project does not meet the standard.',
           'not decided': 'The level is not a decided level.'}
DECIDED_RESULTS = {k: v for k, v in RESULTS.items() if k != 'not decided'}
DECIDED = ['decided, disputed', 'decided, not disputed']
DECIDED_OR_OPEN = ['raised only', 'taken up', 'decided, disputed', 'decided, not disputed', 'set aside']
QUOTE_LEVEL = 'Quote the passage that best shows the level: for "decided, disputed", the dispute or the ruling.'


def _scan_level(placeholder, what):
    """The two ways of stating the scan's reading of a kind, by how sure it was that the kind is at issue."""
    return {
        'scan fairly confident': f'The scan judged that this docket dealt with this kind of {what}, most likely at the '
                                 f'level "{{{placeholder}}}". {CONFIRM}',
        'scan uncertain': f'The scan was unsure whether this docket dealt with this kind of {what} (if it did, most '
                          f'likely at the level "{{{placeholder}}}"). Decide from the documents.'}


# What lifts a kind above "not at issue", and two rulings on levels: without them, kinds are flagged from a
# passing word or from text about a neighbouring kind, and decided where the court never reached the standard.
GROUP_EVIDENCE = ('Answer above "not at issue" only for a standard of this kind that a party argued about this '
                  'project or that the court applied to it. A passing word (such as "historic" in a description), a '
                  'fact recited only as background or as the reason for another ruling, and a standard of a '
                  'neighbouring kind do not count. Your quote must be about a standard of this kind; if the best '
                  'passage you can find is about another kind, the answer is "not at issue".')
GENERAL_QUESTION = ('A general question in the Statement of Questions that covers a whole section or list of criteria '
                    '(such as "all of § 500") disputes only the standards a party argued specifically. A standard it '
                    'covers that the court ruled on without such an argument is "decided, not disputed".')
NOT_REACHED = ('A standard the court found moot or not required (such as a variance it held unnecessary), or sent back '
               'to the municipal panel to review first, is "set aside", not decided or taken up.')


def _group_prompt(key, scan):
    return _paragraphs(
        f'The kind of standard: {GROUPS[key]}.',
        scan,
        f'How far did this docket get with a standard of this kind? {JUDGMENT}',
        '"Disputed" means a party actually contested whether the project meets the standard, including an applicant '
        'appealing a denial on it; a finding the court made only because it runs through every criterion is not '
        f'disputed. {FURTHEST}',
        'A dispute over a condition counts under the group whose standard the condition serves (a challenged phasing '
        'deadline justified by the burden on municipal services is traffic and services).',
        GROUP_EVIDENCE,
        GENERAL_QUESTION,
        NOT_REACHED,
        QUOTE_LEVEL)


GROUP_SCAN = {key: _scan_level(f'G2.{key}', 'standard') for key in GROUPS}
GROUND_STEPS = {key: Step(f'L8_{key}', topics.GROUNDS, title=f'Grounds: {GROUP_NAMES[key]}', when=G.grounds,
    set_item=(G2, key), short_title=GROUP_NAMES[key],
    only_if=G2.applies(key) >= T.check,
    choose=If(G2.applies(key) >= T.sure, 'scan fairly confident', 'scan uncertain'),
    variants={name: _group_prompt(key, scan) for name, scan in GROUP_SCAN[key].items()},
    returns=Record(level=Quoted(OneOf(LEVELS, not_stated=False))))
    for key in GROUPS}

GROUND_RESULTS = {key: Step(f'L8_{key}_result', topics.GROUNDS, title=f'Grounds: {GROUP_NAMES[key]}, result',
    short_title='result',
    when=G.grounds, after=GROUND_STEPS[key], only_if=A(f'L8_{key}', 'level').in_(DECIDED),
    prompt='What did the court decide about whether the project meets this kind of standard?',
    returns=Record(result=OneOf(DECIDED_RESULTS, not_stated=False)))
    for key in GROUPS}

GROUND_CONDITIONS = {key: Step(f'L8_{key}_condition', topics.GROUNDS, title=f'Grounds: {GROUP_NAMES[key]}, condition',
    short_title='condition',
    when=G.grounds, after=GROUND_RESULTS[key], only_if=A(f'L8_{key}', 'level').is_('decided, disputed'),
    prompt='Was the dispute over this kind of standard about a condition the municipality attached, or one a party '
           'asked the court to add, change or remove?',
    returns=Record(condition=YesNo(not_stated=False)))
    for key in GROUPS}

RELIEF_KINDS = {'statutory variance': 'A variance under 24 V.S.A. § 4469 and the bylaw\'s variance criteria '
                                      '(unique circumstances, hardship not created by the applicant, minimum relief).',
                'bylaw waiver': 'A waiver of a dimensional requirement that the town\'s bylaw allows (24 V.S.A. § 4414(8)).',
                'planned development modification': 'A change to dimensional standards approved as part of a planned unit '
                                                    'or residential development (24 V.S.A. § 4417).'}
L8_relief_kind = Step('L8_relief_kind', topics.GROUNDS, title='Kind of dimensional relief', short_title='kind',
    when=G.grounds,
    after=GROUND_STEPS['relief'], only_if=A('L8_relief', 'level').in_(DECIDED_OR_OPEN),
    prompt='Which kind of dimensional relief was this? Answer from the name and the test the documents use, with a '
           'quote.',
    returns=Record(kind=Quoted(OneOf(RELIEF_KINDS))))


# Each other kind of question the scan flags: one call, independent of the others. These flag more often than
# the judgment groups, so they follow up at a 0.5 chance of being at issue, which lost no case in the answer key.
# They run for every docket that proceeds, whether or not the appellant's arguments are stated: a docket
# dismissed before anyone argued the merits is exactly the kind "who can appeal" explains.

# What the one-sentence question must name, for the kinds the step otherwise flags on a passing mention. Here
# rather than in G3, so the scan and the other steps are unchanged.
OTHER_TESTS = {
    'earlier': 'For this kind, the sentence must name an earlier permit or decision, other than the decision under '
               'appeal, and what a party says it settles about this application: that it gives vested rights, binds '
               'because no one appealed it, bars this as a repeat application, limits what may be approved until it '
               'is amended, or already shows the project complies. If it doesn\'t name both, the level is "not at '
               'issue". An earlier decision that matters only to how the appeal runs (when an appeal period started, '
               'what the record holds, which questions are before the court, or whether a changed application can be '
               'reviewed) belongs to who can appeal or to the court managing the appeal. A dispute over which bylaw '
               'rules apply to an amendment is allowed use and defined terms.',
    'appeal': 'For this kind, the sentence must name what a party argued, or the court ruled, would keep the whole '
              'appeal or an appellant from being heard: standing or party status, a late notice of appeal, a decision '
              'that was not final or not appealable, or a changed application the court can\'t review. A sentence '
              'noting that the appeal was filed on time or that a party has status, with nothing argued and no ruling '
              'on it, is "not at issue". Whether one issue or criterion is within the appeal is the court managing '
              'the appeal. Whether an earlier decision bars the application itself (a successive application) is '
              'earlier permits and approvals.',
}


def _other_prompt(key, scan):
    return _paragraphs(
        f'The kind of question: {OTHER_KINDS[key]}.',
        scan,
        'How far did this docket get with a question of this kind? Count it only for this docket\'s appeal, not for a '
        f'sibling docket or a coordinated civil action decided in the same decision. {FURTHEST}',
        'First state, in one sentence, the question of this kind that a party asked the court to decide in this '
        'docket, or that the court decided, in the words of the kind\'s question above. If there is none, say so: '
        'the level is then "not at issue", as it is for a rule, permit or doctrine the decision only recites. Whether '
        'the project meets a standard calling for judgment, and variances or waivers, belong to the judgment '
        'standards.',
        *([OTHER_TESTS[key]] if key in OTHER_TESTS else []),
        QUOTE_LEVEL)


OTHER_SCAN = {key: _scan_level(f'G3.{key}', 'question') for key in OTHER_KINDS}
OTHER_STEPS = {key: Step(f'L9_{key}', topics.GROUNDS, title=f'Other question: {OTHER_NAMES[key]}',
    set_item=(G3, key), short_title=OTHER_NAMES[key],
    only_if=G3.applies(key) >= T.other_check,
    choose=If(G3.applies(key) >= T.sure, 'scan fairly confident', 'scan uncertain'),
    variants={name: _other_prompt(key, scan) for name, scan in OTHER_SCAN[key].items()},
    returns=Record(question=Text(), level=Quoted(OneOf(OTHER_LEVELS, not_stated=False))))
    for key in OTHER_KINDS}


# ---- D · Review standard --------------------------------------------------------------------

L10 = Step('L10', topics.COURT, title='Review standard', when=G.review,
    prompt=_paragraphs(
        '{C1}',
        'Quote the passage that establishes how the Environmental Court heard this appeal of the municipal decision. '
        '"De novo" said of summary judgment, a question of law or the Supreme Court\'s review does not count.'),
    returns=Record(standard=_choice(C1)))


# ---- F · Stay, then its dates; design change, then what it was -----------------------------------

L11a = Step('L11a', topics.STAY_DESIGN, title='Court stayed the permit', when=G.stay,
    prompt=_paragraphs(
        '{D1}',
        'Did the court itself stop construction or stay the permit in this docket? Stays ordered by the town, '
        'automatic stays applied by statute or rule, and motions for a stay denied as moot do not count. '
        f'{QUOTE_IT}'),
    returns=Record(stayed=_yes_none()))

L11b = Step('L11b', topics.STAY_DESIGN, title='Stay dates', when=G.stay, after=L11a, only_if=A('L11a', 'stayed').is_('yes'),
    prompt='Give the dates the court\'s stay started and ended, as precisely as stated (YYYY-MM-DD, YYYY-MM or YYYY), '
           'each with a quote.',
    returns=Record(start=Quoted(DateValue()), end=Quoted(DateValue())))

L12a = Step('L12a', topics.STAY_DESIGN, title='Court changed size or design', when=G.design,
    prompt=_paragraphs(
        '{D2}',
        'Did the court itself impose conditions that change the buildings\' size or design? Changes the municipality '
        f'made do not count. {QUOTE_IT}'),
    returns=Record(changed=_yes_none()))

L12b = Step('L12b', topics.STAY_DESIGN, title='The size or design change', when=G.design, after=L12a,
    only_if=A('L12a', 'changed').is_('yes'),
    prompt='Describe the change the court imposed in one sentence, with a quote.',
    returns=Record(description=Quoted(Text())))


# For each topic the scan thinks may hold a subjective argument (G5), one check that confirms or refutes it. The
# three conditions are the ways a topic is mentioned without such an argument being made: not argued by a party in
# this appeal, about another topic, or resting on a clear rule.
DISCRETION_CONDITIONS = _paragraphs(
    'Is there an argument on this topic that meets all three of these conditions?',
    'First, a party argued it in this appeal as a reason the project should be approved, denied or given conditions. '
    'A passing mention, background facts, harm described only to show who may appeal, an argument made only in a side '
    'motion such as a request to pause the permit, and a finding the court made while going through every criterion '
    'with no party disputing it do not count. A town board\'s finding counts when a party relies on it. Raising it '
    'counts, even if the court hasn\'t addressed it: a question in the Statement of Questions, or an applicant '
    'appealing a denial that rested on it.',
    'Second, it is about this topic. An argument about several topics counts for each of them.',
    'Third, the standard the party relied on calls for judgment, such as whether an effect is "undue", a design '
    '"compatible", a supply "adequate" or a hardship "unnecessary". It does not count when the party relied on a '
    'measurement or list, a definition, a state rule or permit, or a question of law. It still counts when the party '
    'relied on a standard like that and the court settled it with a single fact.',
    'Answer "no" if no argument meets all three, and quote the passage that shows why, such as where the dispute turns '
    'on a measurement or a state rule. Otherwise say whether the court ruled on it, and quote the passage where the '
    'party makes the argument.')


def _discretion_variants(key):
    topic = f'Topic: {GROUPS[key]}.'
    return {
        'scan fairly confident': _paragraphs(
            topic, f'The scan judged that a party made a subjective argument on this topic: "{{G5.{key}}}". {CONFIRM}',
            DISCRETION_CONDITIONS),
        'scan uncertain': _paragraphs(
            topic, f'The scan was unsure whether a party made a subjective argument on this topic (if so, most likely '
                   f'"{{G5.{key}}}"). Decide from the documents.',
            DISCRETION_CONDITIONS)}


DISCRETION_CHECKS = {key: Step(f'L8_{key}_discretion', topics.GROUNDS, title=f'Grounds: {GROUP_NAMES[key]}, subjective argument',
    short_title=GROUP_NAMES[key], when=G.grounds, set_item=(G5, key),
    only_if=G5.applies(key) >= T.check,
    choose=If(G5.applies(key) >= T.sure, 'scan fairly confident', 'scan uncertain'),
    variants=_discretion_variants(key),
    returns=Record(discretion=Quoted(OneOf(G5.options, not_stated=False))))
    for key in GROUPS}

ORDER = [L1a, L1b, L1c, L1d,
         L2a, L2b,
         L3a, L3b, L3c, *KINDS.values(),
         L4a, L4b,
         L5a, L5b, L5c, L5d, L5e, L5g, L5f,
         L6a, L6b, L6c, L6d, L6e, L6f, L6g,
         L7a, L7b, L7c, L7d, L7e,
         *(s for k in GROUND_STEPS for s in (GROUND_STEPS[k], GROUND_RESULTS[k], GROUND_CONDITIONS[k])),
         L8_relief_kind, *DISCRETION_CHECKS.values(), *OTHER_STEPS.values(),
         L10,
         L11a, L11b, L12a, L12b]

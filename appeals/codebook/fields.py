"""Layer 4: fields, one settled value per docket each.

A field takes its step's answer when the step ran and its quote checks out,
otherwise the scan's most likely answer (when it has a scan question), and
otherwise "not stated". A `not_stated_if` rule overrides all of that when an
earlier answer makes the question moot. Codes refer to docs/PIPELINE.md.
"""
from appeals.codebook import court
from appeals.codebook import questions as Q
from appeals.codebook import steps as L
from appeals.codebook import topics
from appeals.graph.expr import StepAnswer as A
from appeals.graph.expr import T
from appeals.graph.nodes import Field
from appeals.graph.values import NONE_FOUND, NOT_STATED, Count, DateValue, ListOf, OneOf, Record, Text, YesNo
from appeals.ingest.dockets import filing_period


def _choice(question):
    return OneOf(question.options, not_stated=True)


def _items(question_set):
    return Record(**{key: YesNo(not_stated=True) for key in question_set.items})


def docket_number_filing(number):
    """The month (128-8-10 Vtec) or year (25-ENV-00114) the docket number says the appeal was filed."""
    return filing_period(number) or 'not stated'


# ---- Scope ---------------------------------------------------------------------------
proceeding = Field('proceeding', topics.SCOPE, label='Kind of proceeding',
                   type=_choice(Q.S1), scan=Q.S1, step=L.L1a, scan_if_unsure=True, path='proceeding',
                   notes=['Answered for every docket, so out-of-scope dockets say what they are.',
                          '"Several, including a municipal permit application" counts as in scope.',
                          'An appeal of a preliminary step on an application, such as sketch plan review, counts as a '
                          'municipal permit application even when the court holds the step was not appealable: those '
                          'appeals are in the study, and the grounds record why they were thrown out.'])
physical_change = Field('physical_change', topics.SCOPE, label='What the permission allows',
                        type=_choice(Q.S2), scan=Q.S2, step=L.L1b, scan_if_unsure=True, path='change',
                        notes=["'Authorize something already built' (after-the-fact permits) and 'no physical change' are out of scope."])
housing_use = Field('housing_use', topics.SCOPE, label='Used for housing',
                    type=_choice(Q.S3), scan=Q.S3, step=L.L1c, scan_if_unsure=True, path='housing',
                    notes=['"Group or care housing" (assisted living, nursing homes, dormitories, group homes) is in scope, '
                           'kept apart from "yes" so it can be left out. Its unit counts are "not stated" unless the '
                           'documents describe dwelling units, except that a denial approved 0.'])
units_effect = Field('units_effect', topics.SCOPE, label='Adds or replaces units',
                     type=_choice(Q.S4), scan=Q.S4, step=L.L1d, scan_if_unsure=True, path='units')

# ---- A · Which decisions -----------------------------------------------------------------
filing_date = Field('filing_date', topics.FILING, label='Filing date', type=DateValue(),
                    step=L.L2a, path='filing_date')
earliest_event = Field('earliest_event', topics.FILING, label='Earliest dated event', type=DateValue(),
                       step=L.L2b, path='earliest_event')
docket_filing = Field('docket_filing', topics.FILING, label='Filing month or year from the docket number',
                      type=DateValue(), from_docket=docket_number_filing,
                      notes=['Read by code from the docket number: 128-8-10 Vtec was filed in August 2010, 25-ENV-00114 in 2025.',
                             'A bound on the filing date (the appeal was filed by then), not the filing date itself.'])
court_filed = Field('court_filed', topics.FILING, label='Filing date in the court\'s index', type=DateValue(),
                    from_docket=court.court_filed, lookup='court index', data=court.DIGEST,
                    notes=['The court\'s own record of the filing, from its case index, which covers cases filed from '
                           '2010 through 2025. Prefer it to the filing date read from the decisions (filing_date).'])
municipality = Field('municipality', topics.TOWN, label='Municipality', type=L.TOWN, step=L.L3c, path='town',
                     notes=['One of Vermont\'s 256 towns, cities, gores and grants, written as the codebook lists them '
                            '(from the Census Bureau); a name shared by a city and a town says which, such as "Rutland City".',
                            'A village belongs to its town; the village is the place (place_within_town). A place that is '
                            'now its own city or town goes under its own name when the documents use it, whenever the '
                            'decision was made: "Essex Junction", a village of Essex until 2022, but "Essex" when the '
                            'documents say only Essex.'])
place_within_town = Field('place_within_town', topics.TOWN, label='Place within the town', type=Text(),
                          step=L.L3c, path='place',
                          notes=['A village or other named area within the town where the project is, such as Quechee in '
                                 'Hartford, when the documents name one. Read loosely and not scored: the town '
                                 '(municipality) is the reliable field.'])
units_added_proposed = Field('units_added_proposed', topics.UNITS, label='Units added: proposed', type=Count(),
                             step=L.L6a, path='proposed',
                             notes=['Units an earlier permit already approved and the project keeps unchanged are not '
                                    'counted, built or not: a revision of an approved development counts only the units '
                                    'it changes.',
                                    'A stated project size, such as "a 40-unit apartment building", is the count unless '
                                    'the documents say some of those units already exist or were approved earlier.',
                                    'One house, dwelling or apartment named without a number is 1.',
                                    '0 when the documents show the project creates no units, such as a subdivision that '
                                    'only creates lots, even with houses planned on the lots or one already on the land; '
                                    '"not stated" when they say some units already exist or were '
                                    'approved earlier but not how many are new, or don\'t let you tell.'])
appeal_partial = Field('appeal_partial', topics.UNITS, label='Appeal covers only part', type=_choice(Q.U2),
                       scan=Q.U2, step=L.L6b, path='partial',
                       notes=['"yes" when the appeal leaves some of the application\'s units, lots or phases out, so '
                              'the municipality\'s decision on those stands, such as an appeal of one phase of a '
                              'decision on several phases or on a master plan and a phase. An appeal of only some '
                              'conditions, issues or variances, or of a procedural step, covers the whole application, '
                              'and so does an application only for one phase of a larger project.'])
units_added_under_appeal = Field('units_added_under_appeal', topics.UNITS, label='Units added: under appeal',
                                 type=Count(), step=L.L6c, path='under_appeal')
housing_lots = Field('housing_lots', topics.UNITS, label='New housing lots', type=Count(),
                     step=L.L6d, path='lots',
                     notes=['Only the lots a subdivision creates for new housing: not the parcel divided, and not a '
                            'remainder lot that keeps an existing home.',
                            '0 when the documents show the project creates no lots; "not stated" when they don\'t let '
                            'you tell.'])
permission_kinds = Field('permission_kinds', topics.KINDS, label='Kinds of permission', type=_items(Q.K1),
                         scan=Q.K1, steps=L.KINDS, path='at_issue')

# ---- B · Who appeals ---------------------------------------------------------------------
town_decision = Field('town_decision', topics.TOWN, label='Town\'s decision', type=_choice(Q.T1),
                      scan=Q.T1, step=L.L3a, path='decision',
                      notes=['One answer for the whole decision: the outcomes are exclusive. A deemed approval counts as approved.',
                             '"Approved" means the documents don\'t say the approval carried conditions, not that it had none: '
                             'decisions often never describe the town\'s conditions.'])
town_decision_date = Field('town_decision_date', topics.TOWN, label='Date of the town\'s decision',
                           type=DateValue(), step=L.L3b, path='decision_date',
                           notes=['The date of the municipal decision appealed in this docket; the written decision\'s date when the vote and the written decision differ.',
                                  'Starts the duration when no exact filing date is stated (duration).'])
appellants_named = Field('appellants_named', topics.APPELLANTS, label='All appellants named', type=_choice(Q.A1),
                         scan=Q.A1)
appellants = Field('appellants', topics.APPELLANTS, label='Appellants', type=ListOf(L.APPELLANT, not_stated=True),
                   step=L.L4a, path='appellants',
                   notes=['Only appellants the documents name as appellants are listed.',
                          '"Not stated" means the list was never established, which is different from an empty list.',
                          'A named group of neighbors counts as neighbors, not as an organization.'])
def lawyer_rows(item, answer):
    """One entry per lawyer who appeared for the appellant, or a single entry when none did."""
    kind = answer['representation']['answer']
    lawyers = answer['lawyers'] if kind == 'represented by a lawyer' else []
    entry = {'appellant': item['name'], 'representation': kind}
    return ([entry | {'lawyer': lawyer['name'], 'firm': lawyer['firm']} for lawyer in lawyers]
            or [entry | {'lawyer': NOT_STATED, 'firm': NOT_STATED}])


appellant_lawyers = Field('appellant_lawyers', topics.APPELLANTS, label='Appellants\' representation',
                          type=ListOf(L.APPELLANT_LAWYER, not_stated=True), step=L.L4b, path='representation',
                          per_item=lawyer_rows,
                          notes=['Asked one appellant at a time, for the first 10 appellants listed; appellant_mix '
                                 'gives how many there are in all.',
                                 'Represented means an attorney appeared for them at any point in the docket. A '
                                 'non-lawyer speaking for them is not representation.',
                                 'One entry per lawyer, so an appellant with two lawyers has two entries. Names and '
                                 'firms are as written; the same lawyer may be spelled differently across dockets.'])
units_added_town_approved = Field('units_added_town_approved', topics.UNITS, label='Units added: town approved',
                                  type=Count(), step=L.L6e, path='town_approved',
                                  notes=['0 when the town denied the application. When only part of the project is '
                                         'under appeal, only that part is counted, as in the court\'s count.'])

# ---- C · Grounds -------------------------------------------------------------------------
# No arguments: the scan sees none, or L7a found none and no follow-up found a judgment standard at issue. One wrong
# "no" from L7a alone no longer blanks the grounds.
_NONE_AT_ISSUE = None
for _key in Q.GROUPS:
    _term = A(f'L8_{_key}', 'level').in_(['not at issue', None])
    _NONE_AT_ISSUE = _term if _NONE_AT_ISSUE is None else _NONE_AT_ISSUE & _term
NO_ARGUMENTS = (Q.G1.p('yes') < T.grounds) | (A('L7a', 'stated').in_(['no', NONE_FOUND]) & _NONE_AT_ISSUE)
arguments_stated = Field('arguments_stated', topics.GROUNDS, label='Arguments stated', type=_choice(Q.G1),
                         scan=Q.G1, step=L.L7a, path='stated',
                         notes=['Only arguments about the municipal decision itself (why it should be upheld, reversed '
                                'or changed) count, including that the municipality\'s process was defective (a deemed '
                                'approval, inadequate findings); arguments only about the procedure of the court appeal, '
                                'such as reinstatement, the filing deadline, standing or jurisdiction, do not. A Statement of Questions asking only whether the '
                                'project complies counts, though it disputes no standard in particular.',
                                'A procedural dismissal whose documents don\'t say what the appellant argued leaves the '
                                'judgment standards (judgment_grounds) and challenged conditions "not stated"; the other '
                                'questions (other_questions) are still answered.'])


def _per_group(kind):
    return Record(**{key: kind for key in Q.GROUPS})


GROUND_NOTES = [
    'One item per kind of judgment standard: ' + '; '.join(f'{k} = {v}' for k, v in Q.GROUP_NAMES.items()) + '.',
    'A judgment standard leaves the outcome to judgment, with no measurable test, and counts only where it is applied '
    'to this project. Disputes over measurable rules, the court\'s procedural discretion, equitable and constitutional '
    'claims, and impacts argued only for standing are not judgment standards; the other questions (other_questions) record them.',
    '"Decided, disputed" means a party contested whether the project meets the standard and the court ruled: that is '
    'what makes a standard central (judgment_central). A finding made only because the court runs through every criterion is '
    '"decided, not disputed".',
    'A general question in the Statement of Questions covering a whole section (such as "all of § 500") disputes '
    'only the standards a party argued specifically; one the court ruled on without such an argument is "decided, '
    'not disputed".',
    'A standard the court found moot or not required, or sent back to the municipal panel to review first, is "set '
    'aside".']
judgment_grounds = Field('judgment_grounds', topics.GROUNDS, label='Judgment standards: how far each got',
                         type=_per_group(OneOf(Q.LEVELS, not_stated=True)), scan=Q.G2, steps=L.GROUND_STEPS,
                         path='level', not_stated_if=NO_ARGUMENTS, notes=GROUND_NOTES)
subjective_arguments = Field('subjective_arguments', topics.GROUNDS, label='Subjective arguments: whether made and decided',
                             type=_per_group(OneOf(Q.G5.options, not_stated=True)), scan=Q.G5,
                             steps=L.DISCRETION_CHECKS, path='discretion', not_stated_if=NO_ARGUMENTS,
                             notes=['One item per topic, the same topics as the judgment standards.',
                                    'A subjective argument is one a party made in this appeal, about this topic, '
                                    'resting on a standard that calls for judgment (such as "undue", "compatible" '
                                    'or "adequate") rather than a measurement, a definition, a state rule or permit, '
                                    'or a question of law. Raising it counts, including in the Statement of '
                                    'Questions or by appealing a denial that rested on it.',
                                    'The follow-up\'s answer when it ran; the scan\'s answer for a topic the scan '
                                    'judged unlikely.'])
judgment_results = Field('judgment_results', topics.GROUNDS, label='Judgment standards: the court\'s result',
                         type=_per_group(OneOf(L.RESULTS, not_stated=True)), steps=L.GROUND_RESULTS, path='result',
                         vouched_by='level', vouchers=L.GROUND_STEPS, if_skipped='not decided', not_stated_if=NO_ARGUMENTS,
                         notes=['"Not decided" for a kind of standard the court did not decide, including one not at issue.',
                                '"Met with conditions" only when a condition is aimed at that kind of standard.'])
judgment_conditions = Field('judgment_conditions', topics.GROUNDS, label='Judgment standards: dispute about a condition',
                            type=_per_group(YesNo(not_stated=True)), steps=L.GROUND_CONDITIONS, path='condition',
                            vouched_by='level', vouchers=L.GROUND_STEPS, if_skipped='no', not_stated_if=NO_ARGUMENTS,
                            notes=['Whether the dispute the court ruled on for that kind of standard was about a '
                                   'condition the municipality attached, or one a party asked the court to add, change '
                                   'or remove.',
                                   '"no" whenever the level is anything other than "decided, disputed".'])
relief_kind = Field('relief_kind', topics.GROUNDS, label='Kind of dimensional relief', type=OneOf(L.RELIEF_KINDS),
                    step=L.L8_relief_kind, path='kind', not_stated_if=NO_ARGUMENTS,
                    notes=['Only "statutory variance" is a variance in the legal sense (24 V.S.A. § 4469). Counts of '
                           'dimensional relief include bylaw waivers and planned-development modifications.'])
OTHER_NOTES = [
    'One item per other kind of question: ' + '; '.join(f'{k} = {v}' for k, v in Q.OTHER_NAMES.items()) + '.',
    'Several kinds can apply to one docket. With the judgment standards (judgment_grounds) they show what an appeal turned on: '
    'for an appeal with no central judgment standard (judgment_central no), the kinds at "decided, disputed" are what it was about.',
    '"Decided, disputed" means a party contested the question and the court ruled on it.',
    'Answered for every docket in scope, including those whose documents don\'t say what the appellant argued, '
    'such as an appeal dismissed as untimely before the merits.']
other_questions = Field('other_questions', topics.GROUNDS, label='Other questions: how far each got',
                        type=Record(**{key: OneOf(Q.OTHER_LEVELS, not_stated=True) for key in Q.OTHER_KINDS}),
                        scan=Q.G3, steps=L.OTHER_STEPS, path='level', notes=OTHER_NOTES)
conditions_challenged = Field('conditions_challenged', topics.GROUNDS, label='A condition was challenged',
                              type=_choice(Q.G4), scan=Q.G4, step=L.L7b, path='challenged', not_stated_if=NO_ARGUMENTS,
                              notes=['Challenges to whether a condition should be imposed or how strict it is, '
                                     'including opposing the removal of one. Not: whether one was met, what one means, '
                                     'or the applicant\'s own unopposed conditions.'])


def condition_challengers(item, answer):
    return [{'condition': item, 'challenged_by': answer['challenged_by']['answer']}]


def condition_outcome(item, answer):
    return [{'condition': item, 'outcome': answer['outcome']['answer']}]


conditions_challenged_by = Field('conditions_challenged_by', topics.GROUNDS, label='Who challenged each condition',
                                 type=ListOf(Record(condition=Text(), challenged_by=OneOf(L.CHALLENGERS)),
                                             not_stated=True),
                                 step=L.L7d, path='challenged_by', per_item=condition_challengers, not_stated_if=NO_ARGUMENTS,
                                 notes=['Up to five conditions per docket; the condition is described in a few words.'])
conditions_outcome = Field('conditions_outcome', topics.GROUNDS, label='What the court did with each condition',
                           type=ListOf(Record(condition=Text(), outcome=OneOf(L.OUTCOMES)), not_stated=True),
                           step=L.L7e, path='outcome', per_item=condition_outcome, not_stated_if=NO_ARGUMENTS,
                           notes=['Up to five conditions per docket. Match to conditions_challenged_by by the '
                                  'condition\'s description.'])

# ---- D · The court -----------------------------------------------------------------------
NOT_FINAL = ((Q.C2.p('yes') < T.final) & ~A('L5a', 'final').is_('yes')) | A('L5a', 'final').in_(['no', NONE_FOUND])
review_standard = Field('review_standard', topics.COURT, label='Review standard', type=_choice(Q.C1),
                        scan=Q.C1, step=L.L10, path='standard')
final_decision = Field('final_decision', topics.COURT, label='A decision ends the docket', type=_choice(Q.C2),
                       scan=Q.C2, step=L.L5a, path='final',
                       notes=["The end of the case is the court's first decision that leaves nothing pending in this docket. Partial rulings don't end it, and later post-judgment proceedings don't extend it.",
                              'A decision on the merits that decides every issue ends the docket even if a judgment order is still to be submitted: the order is a formality, and is often not published.',
                              'An outcome is never inferred from a ruling on a motion.'])
how_ended = Field('how_ended', topics.COURT, label='How the docket ended', type=_choice(Q.C3),
                  scan=Q.C3, step=L.L5b, path='ended', not_stated_if=NOT_FINAL)
court_result = Field('court_result', topics.COURT, label='What the court did', type=_choice(Q.C4),
                     scan=Q.C4, step=L.L5c, path='result',
                     not_stated_if=NOT_FINAL | A('L5b', 'ended').in_(['dismissed', 'settled', 'withdrawn']),
                     notes=['A remand only to issue the approvals the court ordered counts as granted; "sent back" '
                            'means the municipality must decide or reconsider something.',
                            '"Granted" means the documents don\'t say the court attached or kept conditions, not that '
                            'there were none.'])
dismissal_basis = Field('dismissal_basis', topics.COURT, label='Dismissal basis', type=_choice(Q.C5),
                        scan=Q.C5, step=L.L5d, path='dismissal_basis',
                        not_stated_if=NOT_FINAL | A('L5b', 'ended').in_(['decided on the merits', 'settled', 'withdrawn']))

# ---- E · How long ------------------------------------------------------------------------
final_decision_date = Field('final_decision_date', topics.COURT, label='Date of the first final decision',
                            type=DateValue(), step=L.L5e, path='final_decision_date', document_date=True,
                            notes=['A date the judge signed a year before the decision was posted is taken as a '
                                   'misprinted year: the posting year is used.'])
outcome_changed_later = Field('outcome_changed_later', topics.COURT, label='A later decision changed the outcome',
                              type=YesNo(not_stated=True), step=L.L5g, path='changed', not_stated_if=NOT_FINAL,
                              notes=['The case\'s timing and outcome come from the first final decision. "yes" when a '
                                     'later decision of the court in this docket, such as after a Supreme Court remand '
                                     'or on reconsideration, changed that outcome; the later outcome is not recorded.'])
latest_order_date = Field('latest_order_date', topics.COURT, label='Date of the latest order',
                          type=DateValue(), step=L.L5f, path='latest_order_date', document_date=True,
                          notes=['Filled only when no decision ends the docket. It bounds the end of the case from below; it is not the end.'])
court_closed = Field('court_closed', topics.COURT, label='Closing date in the court\'s index', type=DateValue(),
                     from_docket=court.court_closed, lookup='court index', data=court.DIGEST,
                     notes=['When the court finished with the case, from its case index, which covers cases filed from '
                            '2010 through 2025. It usually matches the first final decision (final_decision_date), but '
                            'it can come later, such as after an appeal to the Supreme Court and a remand, or a little '
                            'earlier, such as when the judge ruled from the bench at trial and signed the judgment '
                            'order later. end_date_vs_court compares the two.'])
court_closure = Field('court_closure', topics.COURT, label='How the court\'s index says the case closed',
                      type=OneOf({'after a trial': 'The court\'s index says the case closed after a trial.',
                                  'without a trial': 'The court\'s index says the case closed without a trial, such as '
                                                     'by a ruling on motions, a dismissal, a settlement or a '
                                                     'withdrawal.'}),
                      from_docket=court.court_closure, lookup='court index', data=court.DIGEST,
                      notes=['From the court\'s case index, which covers cases filed from 2010 through 2025. The court '
                             'applies "trial" loosely: some cases it lists as closed after a trial closed within days '
                             'of filing. How the case ended (how_ended) comes from the decisions.'])

# ---- F · Cost to housing -------------------------------------------------------------------
stayed = Field('stayed', topics.STAY_DESIGN, label='Court stayed the permit', type=_choice(Q.D1),
               scan=Q.D1, step=L.L11a, path='stayed',
               notes=['Only stays the court imposed.'])
stay_start = Field('stay_start', topics.STAY_DESIGN, label='Stay start', type=DateValue(), step=L.L11b, path='start')
stay_end = Field('stay_end', topics.STAY_DESIGN, label='Stay end', type=DateValue(), step=L.L11b, path='end')
units_added_court_approved = Field('units_added_court_approved', topics.UNITS, label='Units added: court approved',
                                   type=Count(), step=L.L6f, path='court_approved',
                                   notes=['0 when the court denied the application. When only part of the project is '
                                          'under appeal, only that part is counted, as in the town\'s count.'])

# The final comparisons are derived (derived.units_vs_town): from the counts when both are known, else these.
STATED_NOTES = ['What the documents say directly, such as a court upholding the town\'s approval without '
                'restating its size. The comparisons without "stated" in their name use it only when a count is '
                'missing.']
units_vs_town_stated = Field('units_vs_town_stated', topics.UNITS, label='Units added vs the town\'s decision, as stated',
                             type=_choice(Q.U4), step=L.L6g, path='vs_town', notes=STATED_NOTES)
units_vs_application_stated = Field('units_vs_application_stated', topics.UNITS,
                                    label='Units added vs the application, as stated',
                                    type=_choice(Q.U5), step=L.L6g, path='vs_application', notes=STATED_NOTES)
design_changed = Field('design_changed', topics.STAY_DESIGN, label='Court changed size or design', type=_choice(Q.D2),
                       scan=Q.D2, step=L.L12a, path='changed',
                       notes=["Only changes the court imposed; changes the town made belong to the town's decision."])
design_change = Field('design_change', topics.STAY_DESIGN, label='The size or design change', type=Text(),
                      step=L.L12b, path='description',
                      notes=['A short description of the change, in free text.'])

ALL = [proceeding, physical_change, housing_use, units_effect,
       filing_date, earliest_event, docket_filing, court_filed, municipality, place_within_town, units_added_proposed, appeal_partial,
       units_added_under_appeal, housing_lots, permission_kinds,
       town_decision, town_decision_date, appellants_named, appellants, appellant_lawyers,
       units_added_town_approved,
       arguments_stated, judgment_grounds, subjective_arguments, judgment_results, judgment_conditions, relief_kind, other_questions,
       conditions_challenged, conditions_challenged_by, conditions_outcome,
       review_standard, final_decision, how_ended, court_result, dismissal_basis,
       final_decision_date, outcome_changed_later, latest_order_date, court_closed, court_closure,
       stayed, stay_start, stay_end, units_vs_town_stated, units_vs_application_stated, units_added_court_approved,
       design_changed, design_change]

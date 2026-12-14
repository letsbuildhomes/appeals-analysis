# Pipeline configuration

The current design of what we extract and how, as decided so far. The
[README](../README.md) explains the building blocks (`Question`, `Scan`,
`Gate`, `Base`, `Step`, `Field`, `Derive`). This document fills them
in. Values marked *to set* are still to be decided or tuned.

## Research questions

The pipeline's output is its facts and derived values: one row of
well-structured data per docket, for any question. The research questions
that shaped what it extracts are in [RESEARCH-QUESTIONS.md](RESEARCH-QUESTIONS.md),
with the columns and example queries that answer them. They are not built
into the pipeline, the releases or the MCP server.

Out of scope by decision:
- **Supreme Court proceedings.** The end of a case is the Environmental
  Division's first final decision.
- **Whether appeals were frivolous.**
- **Construction outcomes,** which the decisions can't show.

## Conventions

The conventions and rulings live in the codebook, next to the answers they
govern, so they travel with every run's graph description and every release:

- **Rules every answer follows** are in `appeals/codebook/conventions.py`:
  one row per docket, "not stated" versus "no", closed answers, date
  precision, units added, actors, and what the source can't show. The same
  file has the plain statements of method and reliability that releases put
  first. All three are written for readers of the data, so they never name
  the scan, a step or a threshold; this page covers those.
- **Rulings about one answer** are `notes` on its field or derived value,
  in the same reader's terms: after-the-fact permits (S2), deemed approvals (T1), groups of
  neighbors (`appellants`, `appellant_mix`), procedural dismissals (G1), the
  end of the case (C2), stays and design changes the court imposed (D1, D2),
  unit changes (`unit_change`) and durations (`duration`).

To change a convention or a ruling, edit it there. The dashboard, the
published releases and the MCP server all read it from the graph
description; nothing else repeats it.

## Ingest

### Source

The Vermont Judiciary's opinions library, filtered to the Environmental
division:
`https://www.vtcourts.gov/opinions-decisions?f%5B0%5D=court_division_opinions_library_%3A3`.
It has 25 entries per page, about 2,600 entries in total, posted from 2000 to
the present. Each entry has a title, a posting date, the division, a docket
number, and a `/media/<id>` link that redirects to the PDF.

Every entry is taken. The listing's document-type filter (Opinions, Decisions,
Orders, Judgements) is not used, because it marks the posting era rather than
the kind of document.

**Plausible dates.** Every date read from the listing, a docket number or a
model's reply must be a real calendar date from 1990, when the Environmental
Court was created, to the current year. A listing date outside that range is
dropped, and the entry keeps a note with the date as listed; the listing has
at least one such typo ("03/31/0022"). Saved snapshots are parsed again on
every ingest, so a parser fix reaches entries already stored.

### The court's case index

The Vermont Judiciary provided the Environmental Division's case index on
request: every case filed from 2010 through 2025, with its filing date, short
title, case type, closing date and whether it closed after a trial. It lives in
the codebook as `appeals/codebook/court_cases.tsv`, beside the town list, so
every run reads the same copy; `scripts/court_index.py` writes it from the
court's spreadsheet when a new copy arrives. Case numbers are written the way
docket numbers are (`21-ENV-00012`, `1-1-10 Vtec`).

The index is a second source, for dates only: the graph looks each docket up
by its number (`court_filed`, `court_closed`, `court_closure`), and the
releases publish the whole index as `court_cases`. Each lookup field carries
the file's digest in the graph description, so a new copy changes the graph,
and a release refuses a run made with an older copy.

### Documents

- Each PDF is stored once under the SHA-256 of its bytes. A file must look
  like a PDF and be under 100 MiB.
- Each document keeps every listing entry that links to it: title, posting
  date, listing docket number and media URL.
- Requests go one at a time with a pause between them, retry with backoff on
  429 and 5xx responses, and stop on 403 or a very long Retry-After.

### Page text

For each page, in order:

1. **Native text** from Poppler's `pdftotext` in layout mode.
2. **Usability check.** A page with enough clean native text is kept. A
   sparse or garbled page is rendered to measure its ink:
   - nearly no ink: **blank**,
   - visible content without enough text: **needs OCR**,
   - anything uncertain: **OCR candidate**.
3. **OCR** with Tesseract for pages that need it or are candidates. The page
   is rendered in grayscale, and the Tesseract and Poppler versions are
   recorded with the result.
4. **Selection:**
   - usable native text wins;
   - OCR is chosen when the native text is missing or garbled, or when OCR
     finds much more text;
   - weak OCR (fewer than 10 characters or 2 words, mean confidence under 45,
     or garbled) leaves the page **unresolved**.

A page without usable text still appears in the docket text, as
`[No selected text: STATUS]`, so page numbering stays complete.

### Dockets

A docket is a case. Docket numbers come in two formats: `128-8-10 Vtec`
(sequence-month-year, used until about 2020) and `25-ENV-00114` (year-ENV-
sequence).

Rules, in order:

1. **Heading dockets.** A document's dockets are the numbers after a "Docket
   No." or "Case No." label in the first 3,000 characters of page 1, and only
   when the label is part of the heading:
   - **Where the label sits.** It must begin a column of the caption: at the
     start of a line, after a bracket column (`}` or `|`), or after a wide
     gap.
   - **Mentions and citations are skipped.** These include a label inside a
     sentence, a line that carries on as a sentence after the numbers, a
     left-margin label whose previous line ends mid-sentence with a comma, and
     "Supreme Court Docket No.".
   - **Stacked lists.** Numbers continue down the label's column, so a stacked
     list is read whole. A parenthetical note between stacked numbers doesn't
     end the column.
   - **Normalization.** Dash variants, line breaks and bracket columns between
     a number and "Vtec", footnote markers ("Vtec1") and OCR's letter O for
     zero ("22-ENV-OOO3O") are all read as the plain docket.
2. **Listing fallback.** A document whose heading names no docket uses its
   listing entry's docket. A listing docket that the heading doesn't name never
   creates a docket, because the listing has typos and Supreme Court numbers.
   It is flagged instead.
3. **Membership.** Each docket's documents are all those naming it. A
   document with no docket at all is kept as its own case.
4. **Flags and confirmed caption typos.** A heading docket one digit away from
   the listing docket, one filed after the document was posted, or one whose
   number spells an implausible year, is flagged for review and left as is. An
   implausible year is never used as a filing date. Two documents whose page 1
   caption prints another case's docket number are corrected by SHA-256 override
   (`basis = 'override'`, flag `override_caption_typo`) in `appeals/ingest/dockets.py`.

Documents within a docket are ordered by posting date, then by hash.

### Docket text

```xml
<docket number="…">
<document n="1" title="…" posted="YYYY-MM-DD" dockets="…; …">
<page n="1" source="native|ocr">…</page>
<page n="2" status="blank">[No selected text: blank]</page>
</document>
…
</docket>
```

The text is page markup plus the selected text, with nothing else added.
Quotes cite `document n` and `page n`.

### Length

| | Characters | Tokens (est.) |
|---|---|---|
| Median docket | about 21k | about 5k |
| 99th percentile | about 220k | about 55k |
| Longest | about 420k | about 105k |

Token figures assume 4 characters per token. Jev 1.14 averaged 4.0 on 33
long dockets, but individual dockets ranged from 3.7 to 4.3. A docket must
fit the decision model's standard per-question context (32k tokens for Jev
1.14: the docket plus any one question, the largest about 550 tokens). A
docket estimated at over 28,000 tokens (about 112k characters) is sent in
long-context mode (up to 262k tokens) instead. The margin covers a ratio
down to about 3.6; at 30,000, a 120k-character docket was rejected.

## The extraction graph

**Kinds of question:**
- **Choice:** one option from a fixed set.
- **Yes/no ×n:** a set of separate yes/no questions, one per option.
- **LLM value:** a value the reasoning model supplies with a quote, never
  asked of the decision model.

Every question that could be silent includes "not stated" as an answer.

The questions and values are grouped by topic, in the order of
`appeals/codebook/topics.py`. A scan question's ID is a letter for its topic
and a number; a value only the reasoning model supplies goes by its field
name. "Settles" names the facts a question settles where they differ from it,
and "Feeds" the derived values that read them.

### Scope

| ID | Question | Answers | Asked by | Feeds |
|---|---|---|---|---|
| S1 | What kind of proceeding is this docket? | municipal permit application · several, including a municipal permit application · municipal enforcement · municipal bylaw or policy · other municipal decision · Act 250 permit · ANR stormwater permit · ANR wastewater permit · other state permit or decision · state enforcement · other · not stated | Scan (Choice) | `in_scope` |
| S2 | What would the permission allow physically? | build a new structure · place a structure · convert or renovate an existing building · convert a non-residential use to housing · create building lots · authorize something already built · no physical change · not stated | Scan (Choice) | `in_scope` |
| S3 | Will the structure or lots be used for housing? | yes (dwelling units; lots in a residential district unless shown otherwise; a mostly other project that adds a unit) · group or care housing (assisted living, nursing homes, dormitories, group homes) · no (including seasonal camps, RVs and condominium hotels unless described as year-round dwellings) · not stated | Scan (Choice) | `in_scope` |
| S4 | Does the project add dwelling units (or, for group or care housing, residents' rooms or beds), replace existing ones, or neither? | adds · replaces · neither · not stated | Scan (Choice) | `in_scope` |

**In scope (`in_scope`)** = S1 is a municipal permit application, alone or with other
decisions in the docket ∧ S3 yes or group or care housing ∧ (S4 adds or replaces ∨
S2 creates lots) ∧ S2 is not "already built" or "no physical change". Group and
care housing (assisted living, nursing homes, dormitories, group homes) counts as
housing but keeps its own answer, so an analysis can leave it out. Act 250 and
state permit appeals are out of scope even when the project is housing, including
an Act 250 appeal decided together with the town's appeal under its own docket
number: that project is counted once, through the town's docket. An appeal of a preliminary
step on an application, such as sketch plan review, counts as a municipal
permit application even when the court holds the step was not appealable:
those appeals are housing projects that were appealed, and why they were
thrown out is data the study wants.

S1 is one question about the whole proceeding rather than "is it municipal?"
and "what kind of municipal action?" asked separately. A docket is one
proceeding, so its kinds exclude each other, and the out-of-scope kinds are
kept: every row says what its docket is, including Act 250 and state permit
appeals. Stormwater and wastewater permits from the Agency of Natural
Resources have their own answers because they are of interest beyond this
study. The kind of municipal permission (subdivision, site plan and so on) is
not part of S1: one decision often grants several, so it is asked as a set
(K1).

### Filing dates

| ID | Question | Answers | Asked by | Feeds |
|---|---|---|---|---|
| F1 | Does a document state the date the appeal was filed? If so, what is it? (`filing_date`) | yes · no → date + precision | Scan (Choice); value from L2a | `duration` |
| `earliest_event` | If not, the earliest dated event showing the appeal existed | date + precision | L2b (LLM value) | `duration` |
| `docket_filing` | The month or year the docket number gives | date + precision | code, from the docket number | `duration` |
| `court_filed` | The filing date in the court's index | date · not stated | code, looked up in the court index | `duration` |

### The town's decision

| ID | Question | Answers | Asked by | Feeds |
|---|---|---|---|---|
| T1 | What did the municipal decision appealed to this court decide? When several municipal bodies decided in turn, the last one. And its date. (`town_decision`, `town_decision_date`) | approved (no conditions mentioned) · approved with conditions (conditions mentioned) · approved in part (and denied in part) · denied · not stated → date + precision | Scan (Choice); confirmed by L3a; date from L3b | `court_changed_outcome`, `duration`, `last_permission` |
| `municipality`, `place_within_town` | In which Vermont town or city is the project, and in which village or other named area within it? | one of Vermont's 256 towns, cities, gores and grants · not stated; a place name, read loosely and not scored · not stated | L3c (LLM value, checked against the list) | — |

**The town** is asked of the reasoning model rather than the scan: it only
matters for dockets in scope, which are the ones that reach the steps. The
model writes the name; code checks it against the Census Bureau's list of
Vermont's 256 towns, cities, gores and grants
(`appeals/codebook/vermont_towns.tsv`), which is never put in the prompt. A
name off the list goes back with the names it most likely meant: "Saint
Johnsbury" gets "St. Johnsbury", and "Rutland" gets "Rutland City or Rutland
Town", since four names (Barre, Newport, Rutland and St. Albans) belong to
both a city and a town. A village is not a town: it is recorded as the place
within its town.

### Kinds of permission

| ID | Question | Answers | Asked by | Feeds |
|---|---|---|---|---|
| K1 | Which kinds of permission are at issue? (`permission_kinds`) | subdivision · site plan · planned development or master plan · conditional use · variance (the statutory variance only; a waiver is "other") · zoning permit · other | Scan (Yes/no ×7); each flagged kind confirmed by its own L3 step | — |

### Appellants and their lawyers

| ID | Question | Answers | Asked by | Feeds |
|---|---|---|---|---|
| A1 | Are all appellants named, rather than "X, et al."? (`appellants_named`) | yes · no | Scan (Choice); context for L4 | `appellant_mix` |
| `appellants` | For each appellant: who are they? | applicant or owner · individual neighbor · group of neighbors · other organization · municipality · state agency · other · not stated | L4a (LLM value) | `appellant_mix` |
| `appellant_lawyers` | For each of the first 10 appellants: was an attorney their lawyer at any point in the docket, and who? | represented by a lawyer · self-represented · not stated → lawyer names and firms | L4b, once per appellant (LLM value) | `appellant_mix` |

### Arguments and grounds

A **judgment standard** is one the project must meet whose terms leave the outcome to judgment, with no
measurable test (a number, distance or list), counted only where it is applied to this project rather than
merely quoted in a list of criteria. Not judgment standards: disputes over whether a measurable rule was met,
the court's own procedural discretion, equitable claims such as estoppel, constitutional tests, and impacts
argued only to show standing. A standard is **central** when a party contested whether the project meets it
and the court ruled on it ("decided, disputed"). Every other kind of question an appeal can turn on is asked
the same way (G3), so a docket shows every kind it dealt with, and an appeal with no central judgment standard
shows what it turned on instead (`what_was_central`).

A **subjective argument** (G5) is narrower than a judgment standard at issue: a party made it in this appeal,
about this topic, resting on a standard that calls for judgment ("undue", "compatible", "adequate") rather than a
measurement, a definition, a state rule or permit, or a question of law. Raising it counts, including in the
Statement of Questions or by appealing a denial that rested on it. G2 asks how far a topic's judgment standard
got; G5 asks whether anyone actually made such an argument, judged by the argument rather than by the topic
coming up. `discretion_at_issue` and `discretion_decided` come from G5 and its follow-ups.

**Why G5 is shaped this way.**
- **The scan's "no" is reliable, its "yes" is not:** a subjective argument on one topic spills onto its
  neighbors, and a topic that is only mentioned looks argued. So a follow-up runs from a 0.3 chance up and
  confirms or refutes each "yes".
- **One specific question per topic, not a list of arguments:** listing each topic's arguments and classifying
  them missed arguments, listed the court's own findings and changed between runs.

**Why these questions are shaped this way.**
- **One level question per kind,** not "at issue?" and "how far?" separately: the two gave the same answers.
- **Kinds grouped by what moves together:** 21 topics became the 7 judgment groups, and 25 candidate other
  questions became 9. Catch-alls ("another standard", "any discretion?") were dropped: the decision model
  can't answer "none of these", and a broad question fired on discretion of every kind.
- **Each question says what does not count and where it goes,** because the decision model sees one
  question at a time. That is what fixed site design and the two other questions that over-flagged.
- **"Decided, disputed" defines central:** it separates real disputes from the findings a court makes only
  because it runs through every criterion.
- **Conditions are a form, not a topic:** a follow-up asks whether each dispute was about a condition, and
  G4 catches challenges no group does.
- **Close calls get a follow-up:** answers below a top probability of 0.6 change between scans, so the
  follow-ups are worded by that line.

| ID | Question | Answers | Asked by | Feeds |
|---|---|---|---|---|
| G1 | Do the documents say what the appellant argued? (`arguments_stated`) | yes · no (G2 and G4 are "not stated" when the scan sees no arguments, or L7a finds none and no G2 follow-up finds a standard at issue) | Scan (Choice); confirmed by L7a | — |
| G2 | For each of seven kinds of judgment standard, how far did the docket get with it? Kinds: character and fit (character of the area; scale, design or appearance; scenic effects) · historic · neighbor effects (nuisance; privacy, light, air) · traffic and services (traffic, access, street layout; schools, fire, municipal water and sewer) · water and environment (water supply, wastewater, stormwater, flooding, natural resources) · site design (landscaping, screening, buffers, open space, planned-development design criteria, only where argued about itself) · dimensional relief (variances and waivers) (`judgment_grounds`, `judgment_results`, `judgment_conditions`, `relief_kind`) | not at issue · raised only · taken up · decided, disputed · decided, not disputed · set aside → result (met · met with conditions · partly met · not met), whether the dispute was about a condition, and for dimensional relief which kind (statutory variance · bylaw waiver · planned-development modification) | Scan (Choice ×7); each kind with a 0.3 or higher chance of being at issue followed up by its own L8 conversation: the level, then the result if decided, then the condition if decided and disputed (otherwise not decided and no) | `judgment_central`, `judgment_at_issue`, `what_was_central` |
| G5 | For each of the same seven topics, did a party make a subjective argument, and did the court rule on it? (`subjective_arguments`) | no · yes, not decided · yes, decided | Scan (Choice ×7); each topic with a 0.3 or higher chance of "yes" followed up by L8_<kind>_discretion, which confirms or refutes it | `discretion_at_issue`, `discretion_decided` |
| G3 | For each of nine other kinds of question, how far did the docket get with it? Kinds: measurable rules (setbacks, height, lot size and frontage, density, parking) · allowed use and defined terms (including how a rule is measured, when that is disputed) · nonconforming uses and structures · municipal process (notice, hearing, completeness, defects in the town's decision) · who can appeal (standing, timeliness, jurisdiction) · earlier permits and approvals (vested rights, unappealed permits, repeat applications, compliance) · property rights (title, easements, covenants) · constitutional and equitable claims (vagueness, takings, fair housing, estoppel) · other permits (Act 250, state wastewater or stormwater) (`other_questions`) | the same six levels as G2 | Scan (Choice ×9); each kind with a 0.5 or higher chance of being at issue followed up by its own L9 step | `what_was_central` |
| G4 | Did a party challenge a condition attached to the permit, arguing whether it should be imposed or how strict? (`conditions_challenged`, `conditions_challenged_by`, `conditions_outcome`) | yes · no → for each challenged condition (up to 5): what it requires, who challenged it, what the court did | Scan (Choice); confirmed by L7b, then L7c–e | — |

### The court's decision

| ID | Question | Answers | Asked by | Feeds |
|---|---|---|---|---|
| C1 | How did the court hear the appeal? (`review_standard`) | de novo · on the town's record · not stated | Scan (Choice); quoted by L10 | — |
| C2 | Does a decision leave nothing pending in this docket? (`final_decision`) | yes · no | Scan (Choice); confirmed by L5 | `duration` |
| C3 | If so, how did the docket end? (`how_ended`) | decided on the merits · dismissed · settled · withdrawn · not stated | Scan (Choice); confirmed by L5 | `court_changed_outcome` |
| C4 | If decided on the merits, what did the court do with the application? (`court_result`) | granted (no conditions mentioned) · granted with conditions (conditions mentioned) · granted in part (and denied in part) · denied · sent back to the municipality · not stated | Scan (Choice); confirmed by L5 | `court_changed_outcome`, `last_permission` |
| C5 | If dismissed, on what basis? (`dismissal_basis`) | standing · timeliness · jurisdiction · mootness · other · not stated | Scan (Choice); confirmed by L5 | — |
| `final_decision_date` | Date of the court's first decision leaving nothing pending | date + precision | L5e (chained after L5a) | `duration` |
| `outcome_changed_later` | Did a later decision of the court in this docket (after a Supreme Court remand, or on reconsideration) change the first final decision's outcome? | yes · no · not stated | L5g | — |
| `latest_order_date` | If no decision ends the docket: date of the latest order | date + precision | L5f | `duration` |
| `court_closed` | The closing date in the court's index | date · not stated | code, looked up in the court index | `duration`, `end_date_vs_court` |
| `court_closure` | How the court's index says the case closed | after a trial · without a trial · not stated | code, looked up in the court index | — |

The scan reads the whole docket at once, so C2–C5 describe the docket as a
whole.

**Misprinted years.** Judges sometimes sign a decision with the previous year.
`final_decision_date` and `latest_order_date` are the dates documents were
signed, so code compares each with the day the quoted
document was posted: a date one year before the posting, give or take three
days, takes the posting year, unless a quoted document was posted within two
months after the date as stated. The fact keeps the date as stated and a note.

**The court's closing date** is when the court finished with the case. It
usually matches the first final decision, but it comes later when the case
went on, such as to the Supreme Court and back, and a little earlier when the
judge ruled from the bench at trial and signed the judgment order afterwards.
The duration therefore ends at the first final decision, and uses the closing
date only as the latest the end could be: when the decisions show no final
decision, or when the decision found is dated more than six months after the
closing, too late to be the one that ended the case. `end_date_vs_court` flags
the dockets where the two differ by more than a week.

### Units added

| ID | Question | Answers | Asked by | Feeds |
|---|---|---|---|---|
| U1 | How many new dwelling units would the project add, as proposed? (`units_added_proposed`) | stated? → count | Scan (Choice); value from L6a | `unit_change` |
| U2 | Is the appeal limited to part of the proposal? How many units added in that part? (`appeal_partial`, `units_added_under_appeal`) | yes · no · not stated → count | Scan (Choice); values from L6b, L6c | `unit_change` |
| U3 | How many new building lots for housing would the application create? (`housing_lots`) | stated? → count | Scan (Choice); value from L6d | — |
| U4 | Did the court's result change the number of units added from what the municipality approved? (`units_vs_town`) | more · fewer · same · not stated | Derived: from the L6 counts when both are known, else L6g with a quote (`units_vs_town_stated`). The scan's U4 only opens the counts gate | `court_changed_outcome`, `unit_change` |
| U5 | Did it change the number of units added from what the application proposed? (`units_vs_application`) | more · fewer · same · not stated | Derived: from the L6 counts when both are known, else L6g with a quote (`units_vs_application_stated`). The scan's U5 only opens the counts gate | `unit_change` |
| `units_added_town_approved` | How many new dwelling units did the municipality approve? | count · not stated | L6e (LLM value) | `unit_change` |
| `units_added_court_approved` | How many new dwelling units did the court approve? | count · not stated | L6f (LLM value) | `unit_change` |

The four unit counts (L6a, L6c, L6e, L6f) share one list of counting rules.
A unit is new if it does not exist yet and no earlier permit approved it. A
permission that only creates lots adds 0, even if houses are planned on the
lots or one already stands on the land. One house, dwelling or apartment named
without a number is 1. A stated project size, such as "a 40-unit apartment building", is the count,
unless the documents say some of those units already exist or were approved
earlier. The count is "not stated" when the documents say that, but not how
many units are new.

An appeal covers only part (L6b) when it leaves some of the application's
units, lots or phases out, so the municipality's decision on those stands. An
appeal that disputes one phase of a decision on several phases, or on a master
plan and a phase, covers only part. An appeal of only some conditions, issues
or variances, or of a procedural step, covers the whole application, and an
application only for one phase of a larger project is a whole application.
When only part is under appeal, the town's and the court's counts cover that
part.

### Stay and design change

| ID | Question | Answers | Asked by | Feeds |
|---|---|---|---|---|
| D1 | Did the court stop construction or stay the permit? Dates? (`stayed`, `stay_start`, `stay_end`) | yes · no → start, end | Scan (Choice); confirmed by L11 | — |
| D2 | Did the court impose conditions that change the buildings' size or design? (`design_changed`, `design_change`) | yes · no | Scan (Choice); confirmed by L12 | — |

### Gates

Thresholds are in `config.toml`, set against the answer key.

| Gate | Condition | Passes to |
|---|---|---|
| Scope | P(in scope) from S1–S4 above a low threshold (0.05): continue, with L1 checking scope first. At or below it: stop. Real cases can scan low and confident scans can be out of scope, so the threshold is low and every docket that continues is checked. | L1, then all steps / stop |
| Counts | U1, U2 or U3 stated, or U4/U5 is more or fewer at or above `counts` (0.3) | L6 |
| Grounds | G1 yes at or above `grounds` (0.3, low so dockets with arguments are rarely skipped) | L7, L8 |
| Review | C1 is not "not stated" | L10 |
| Final | C2 at or above `final` (0.1, low so L5a checks endings the scan doubts) | L5 |
| Stay | D1 at or above threshold | L11 |
| Design | D2 at or above threshold | L12 |

Every follow-up step reads **one number**: the scan's probability of the claim the step checks. For a K1
item or G4 that is P(yes); for a kind in G2 or G3 it is the chance the kind is at issue at all,
1 − P(not at issue). The same number decides both whether the step runs and how it is asked:

| That number | What happens |
|---|---|
| below the low bound (`check` 0.3; `other_check` 0.5 for G3) | no step; the field keeps the scan's answer |
| from the low bound up to `sure` (0.6) | the step runs, told the scan was unsure, and asked to decide |
| `sure` or above | the step runs, told the scan's reading, and asked to confirm or refute it |

For a kind in G2 or G3, the scan's reading is its most likely level among those that count as at issue.
`sure` also labels every scan answer stated as a claim ("fairly confident" or "uncertain"). It is 0.6
because answers at or above it repeated exactly when the grounds experiments asked the same questions
twice, and closer calls did not. The low bounds differ by question: they trade cost against missed cases,
and G3's kinds come up often enough that 0.5 lost no case in the answer key.

An out-of-scope docket keeps its scan answers and makes no reasoning-model
calls.

### Steps

Each step asks the reasoning model for **one detail**, with the quote that
supports it, and returns JSON of the step's type. Details that depend on each
other run as a chain: one conversation, in which each step names the step it
follows and sees every exchange along that line. A chain is a line, or a tree
where one step has two possible follow-ups; a step never follows two steps. A
step runs only if earlier answers call for it (its *only if*): how the docket
ended is asked only once a final decision is found, and the dismissal basis
only if it was dismissed. Every step starts from the docket's cached `Base`:
the framing, the docket text, and every scan answer as a claim. The step's own
question states again the claims it checks, so most steps confirm or refute
rather than answer from scratch. The full set of claims stays in the Base on
purpose: it is a map of the docket the steps lean on. Taking it out (tried in
October 2026) cost accuracy in the grounds steps and doubled their reasoning,
at the price that a change to any question's wording, or to `sure`, reruns
every step. A step in a chain replays the earlier steps' turns exactly as they
were sent and received, then appends its own question, so each request extends
the one before it and the provider's prefix cache covers the whole chain so
far. Every question ends with the reply's JSON schema and what each answer
option means, so a definition written once on the question or the step reaches
the model.

A reply that isn't valid JSON of the step's type goes back to the model with
the errors (twice by default) before the step fails. A reply cut off at the
output limit, or an empty one, is not a mistake the model can correct: the
same request is sent again unchanged (twice by default). Every attempt
records the stop reason the API reported.

Steps are numbered by chain, in the order the chains run, and lettered by
their order within the chain: L5 is the court's chain, L5a to L5g. A step that
is asked once per flagged item is named after its item, as in L3_variance, and
says so in its `set_item` (K1, "variance"): the steps settling one scan set's
items are a family, which the graph draws as one box. A family's step may
start a short conversation of follow-ups, as L8_water does with L8_water_result.

Every question, gate, step, fact and derived value names one **topic**, from
the ordered list in `appeals/codebook/topics.py`, such as "Units added" or
"Arguments and grounds": the conversations about one subject, with the scan
questions that open them and the facts they settle. Topics organize reading:
the dashboard draws one row per topic, the case page groups a docket's facts
by them, and the MCP server's `describe` takes a topic. They change one thing
about the data: the scope topic's facts and derived values are reported for
every docket, in scope or not.

Steps run in the order listed. A step can depend on an answer from another
chain only through its *only if*, never through context: the units the court
approved (L6f) follow the other counts, and run only if the court's chain
found the application granted or denied, which is why the court's chain (L5)
runs before the counts (L6). When a scope step finds the docket out of scope,
the remaining steps are skipped. A scope step that answers "not stated" does
not end the chain, and the scope field keeps the scan's answer: a step that
can't tell doesn't take a docket out of the study.

| Step | Gate | Only if | Asks for | Follows |
|---|---|---|---|---|
| L1a–d Scope | scope | — | S1, S2, S3, S4, one at a time (L1b puts lot-line and boundary adjustments that create no new building lot in "no physical change"); each halts the docket when it rules scope out, reading each answer as the facts will: one that is "not stated" or has no verified quote falls back to the scan's | the scope step before it |
| L2a Filing date | — | — | the filing date as a document states it | — |
| L2b Earliest event | — | L2a not stated | the earliest dated event showing the appeal existed | L2a |
| L3a Town decision | — | — | T1 | — |
| L3b Town decision date | — | — | the date of that decision (the written decision's, when the vote differs) | L3a |
| L3c Town and place | — | — | the town or city, as the state writes it, and the place within it | L3b |
| L3 per kind | — | that K1 kind flagged | whether that kind of permission is at issue | — |
| L4a Appellants | — | — | each appellant's name and role (A1 says whether the list can be complete) | — |
| L4b Lawyers, per appellant | — | — | for each of the first 10 appellants L4a listed, one call: represented by an attorney at any point, self-represented or not stated, and the lawyers' names and firms | L4a |
| L5a Final decision | final | — | whether a decision leaves nothing pending, quoting the first | — |
| L5b How it ended | final | L5a yes | C3 | L5a |
| L5c Result | final | L5b on the merits | C4 | L5b |
| L5d Dismissal basis | final | L5b dismissed | C5 | L5b |
| L5e End date | — | L5a yes | the date of that decision | L5a |
| L5g Outcome changed later | — | L5a yes | whether a later decision in this docket changed the outcome | L5a |
| L5f Latest order | — | L5a not yes | the date of the latest dated order | L5a |
| L6a Units added: proposed | counts | — | U1 | — |
| L6b Partial appeal | counts | — | U2 | L6a |
| L6c Units added: under appeal | counts | L6b yes | units added in the part under appeal | L6b |
| L6d Housing lots | counts | — | U3 | L6a |
| L6e Units added: town | counts | — | the units the town approved | L6c |
| L6f Units added: court | counts | L5c granted (with or without conditions) or denied | the units the court approved | L6e |
| L6g Units added: court against town and application | counts | as L6f | U4 and U5 with a quote, used only when a count is missing | L6f |
| L7a Arguments stated | grounds | — | G1 | — |
| L7b Condition challenged | grounds | G4 yes at or above `check` | G4 | L7a |
| L7c Which conditions | grounds | L7b yes | each challenged condition, described in a few words | L7b |
| L7d Who challenged, per condition | grounds | — | for each of the first 5 conditions L7c listed, one call: who challenged it | L7c |
| L7e The court's ruling, per condition | grounds | — | for each of the first 5 conditions, one call: upheld, struck, changed, added, refused or not decided | L7c |
| L8 per kind of judgment standard | grounds | that G2 kind flagged | G2 for that kind: its level, quoted | — |
| L8_…_result | grounds | that kind decided (disputed or not) | the court's result: met, met with conditions, partly met or not met | L8 for that kind |
| L8_…_condition | grounds | that kind "decided, disputed" | whether the dispute was about a condition | L8_…_result |
| L8_relief_kind | grounds | L8_relief at a level above "not at issue" | which kind of dimensional relief | L8_relief |
| L8_<kind>_discretion | grounds | G5 for that topic at a 0.3 or higher chance of "yes" | G5 for that topic: whether an argument meets all three conditions (argued by a party in this appeal, about this topic, resting on a standard that calls for judgment), and whether the court ruled on it, quoted | — |
| L9 per other kind of question | — | that G3 kind flagged (every docket that proceeds, arguments stated or not) | G3 for that kind: the question in one sentence, then its level | — |
| L10 Review standard | review | — | the passage establishing how the court heard the appeal | — |
| L11a Stay | stay | — | whether the court itself stayed the permit (excluding town stays, automatic stays by statute or rule, and stay motions denied as moot) | — |
| L11b Stay dates | stay | L11a yes | start and end | L11a |
| L12a Size or design | design | — | whether the court itself imposed such conditions | — |
| L12b The change | design | L12a yes | a one-sentence description, quoted | L12a |

A reasoning-model answer with a verified quote overrides the scan's answer. A
quote is verified when its words appear in order on the cited page, or start
there and run onto the next page. Case, punctuation, quote marks and spacing
don't count, an ordinal split by a space ("26 th") is one word, and the page
may have short numbers the quote leaves out: footnote markers printed in the
middle of a sentence. A quote of five words or more that is on another page of
the docket is verified there; its document and page are corrected, and
`cited` keeps where the answer said it was. Stored answers are checked again
whenever a run reuses them, so a change to these rules applies to every run
after it without new model calls.
For the yes/no steps about whether something happened (L3_*, L5a, L6b, L7a,
L7b, L11a, L12a), the step may also answer "none found": the documents show
nothing of the kind, so no passage can show it. That needs no quote, overrides
the scan too, and is recorded as "no", with the trace marking it. Each
override is logged as a disagreement, and those logs are the data for tuning
thresholds. A field can also be "not stated" by rule when an earlier answer
makes it moot: G2 and G4 when no arguments are stated, C3–C5 and `outcome_changed_later` when the `final` gate fails or L5a finds no
final decision, C4 unless the docket was decided on the merits, and C5 unless
it was dismissed.

### Derived fields

| Field | What | From |
|---|---|---|
| `in_scope` | In scope | S1–S4 (L1's answers when it ran) |
| `court_changed_outcome` | Whether the court ended somewhere different from the town: outcomes compared without their conditions | C3, C4 and U4, against T1 |
| `unit_change` | Change in units added: against the town (court approved − town approved) and against the application (court approved − proposed, or the part under appeal when the appeal covered only part); U4 and U5 give the direction when counts aren't stated | U1, U2, U4, U5, `units_added_town_approved`, `units_added_court_approved` |
| `duration` | Duration in days, as a range: the kind (exact, between, at least, at most or unknown), the fewest and most days (`days_min`, `days_max`), and each end's earliest and latest possible day with the field each came from. Start: the court's filing date, else the filing date (F1) when stated to the day; else the town's decision date when stated to the day and not after the latest possible filing day; else from the earliest to the latest possible filing day that the filing date, the earliest event, the docket number and a town decision known to the month allow. End: the first final decision, over the days its date allows; when it is more than six months after the court's closing date, or there is none, no later than the closing date and no earlier than the latest order; else no earlier than the latest order, with no latest day. The fewest days run from the latest start to the earliest end, the most from the earliest start to the latest end | `court_filed`, `filing_date`, `earliest_event`, `docket_filing`, `town_decision_date`, `final_decision_date`, `court_closed`, `latest_order_date` |
| `end_date_vs_court` | The first final decision against the court's closing date: same (within a week), court later, court earlier, or not stated when either is missing or not to the day | `final_decision_date`, `court_closed` |
| `last_permission` | Last observed permission: the court's result, or else the town's decision | C4, T1 |
| `appellant_mix` | Appellant mix, folding groups of neighbors into neighbors; the count is unknown when A1 is no or any appellant is a group of neighbors. Representation counts each appellant once and covers the appellants L4b asked about (representation_of) | A1, `appellants`, `appellant_lawyers` |
| `judgment_central` | A judgment standard was central: any kind of G2 at "decided, disputed" | G2 |
| `judgment_at_issue` | A judgment standard was at issue: any kind of G2 above "not at issue" | G2 |
| `discretion_at_issue` | A subjective argument was made: any topic of G5 at "yes", decided or not | G5 |
| `discretion_decided` | A subjective argument was decided: any topic of G5 at "yes, decided" | G5 |
| `what_was_central` | What was central: a judgment standard; other questions only (G3, no judgment standard at "decided, disputed"); or nothing | G2, G3 |

### Calls per docket

- **Out of scope:** one decision-model request and no reasoning-model calls.
- **In scope:** the same request, plus roughly 15 to 40 small reasoning-model
  calls on one cached `Base`, depending on the gates, the flagged items and
  the answers along each chain.

## Models and thresholds

The reasoning model is DeepSeek Flash. Any model reached through the Anthropic
or OpenAI API can be added as a file in `providers/` and chosen in
`config.toml`.

The gate thresholds and the long-context threshold (28,000 estimated tokens)
are set in `config.toml`, against the answer key described in
[IMPROVING.md](IMPROVING.md).

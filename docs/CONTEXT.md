# Context for whoever works here next

This project is a rewrite. An earlier version, `~/src/court-appeals-analysis`,
was an exploratory prototype. It answered the same research questions, but it
grew a large framework, layers of versioning, and labeling rules written case
by case. This repository keeps what was learned and leaves the rest behind.
This page is the part worth knowing. The [README](../README.md) says what we're
building, and [PIPELINE.md](PIPELINE.md) gives the current design in detail.
[IMPROVING.md](IMPROVING.md) is how improvement passes against the answer key
are run and judged: read it before changing the pipeline.

## The research

The study concerns appeals of town land-use decisions about **new housing**
heard by the Vermont Environmental Division, as seen through its published
decisions. "New housing" means the permission at issue lets someone build,
place or convert a structure that will contain dwelling units, or create lots
for housing. Turning a non-residential space into dwelling units counts, with
or without construction. Enforcement, changes of occupancy that create no
dwelling units, and accessory work are out of scope, and so are permits for
something already built. The research questions
are in [RESEARCH-QUESTIONS.md](RESEARCH-QUESTIONS.md). They guided what we
extract, but the pipeline's output is a general set of facts about each docket,
and the MCP server lets users ask their own questions of it.

The decisions are the source of every answer except the court's own filing
and closing dates, which come from its case index (cases filed 2010–2025,
provided by the Vermont Judiciary; see [PIPELINE.md](PIPELINE.md)). That
sets hard limits on what can be claimed:
- appeals that left no published decision are not described, though the
  index lists them for 2010–2025;
- before 2010 and after 2025, a missing final decision doesn't prove a case
  is still open;
- nothing here shows whether homes were built.

## The corpus

The old project's `analysis/doc-types/` and `analysis/case-length/` pages
measure the corpus in full.

- **The court's type tag can't filter.** The listing's document-type filter
  splits by era: almost everything posted before 2017 is tagged "Opinions"
  and almost everything after is "Decisions". Every document is some kind of
  ruling.
- **Which documents carry which facts.** Background facts (the project, the
  town's decision, the appellants, the grounds, the filing date) come mainly
  from merits and summary judgment decisions. End dates and outcomes come
  from merits decisions, post-judgment rulings and judgment orders. Dropping
  any document type would cost end dates, so all documents are kept.
- **Most dockets have one document,** and many have no document that says
  outright that it ends the case ("This concludes the matter").
- **A few dockets are very long.** They exceed the decision model's standard
  context and need its long-context mode. Most are Act 250 and state-permit
  disputes with one very long merits decision.
- **Shared decisions are copied.** A decision issued in several dockets
  appears in full in each docket's text, so some sibling dockets have
  identical text. That costs extra calls, and it means extraction must keep to
  the docket at hand.

## The decision model

TypeSafe's **Jev** is the first decision model. Its docs are at
`https://docs.typesafe.ai/llms.txt`, and they are the source of truth; check
them before integrating.

- **Request shape.** One request carries a `state` (the docket text) and any
  number of named questions. Each question is a `choice` (up to 255 options),
  a yes/no `noul`, or a `score` (2–10 ordered levels).
- **Answers.** Jev returns probabilities only: no text and no quotes. That is
  why every answer that needs evidence goes through a reasoning-model step.
- **Limits** (Jev 1.14): 32k tokens for each question (the state plus that
  question) and 64k for the whole request. The header
  `TypeSafe-Danger-Zone-Long-Context: true` raises both to 262k, at some cost
  in speed and accuracy. All dockets fit in that mode.
- **Pricing.** Input tokens only, about $0.042 per million.

Code reaches it only through the decision-model interface described in the
README, so it can be swapped out.

## What the prototype taught us

- **Definitions first.** The prototype started extracting before its
  definitions were settled. Rules then grew one surprising case at a time
  until nobody could see the whole. Here the question list in PIPELINE.md is
  the definition, and the code follows it.
- **"Unknown" and "no" are different answers.** Treating them alike was a
  constant source of errors.
- **Never infer an outcome from a ruling on a motion.** Interim rulings are
  common, and a long case can end in the record with trial still pending.
- **Keep to this docket.** Shared decisions discuss several dockets, and facts
  leak between them.
- **Say who did it.** Effects need an actor. "Housing changes" quietly mixed
  changes the town made with changes the court made until the rule said "the
  court".
- **Score everything that is structured.** The prototype scored a hand-picked
  list of facts, so some structured data, such as each appellant's role, was
  never measured.
- **Prefer small closed questions.** Large prompts that ask for a whole record
  at once are hard to test and hard to fix.

## The reference set

The answer key in `data/answer-keys/full-2026-10/` (64 dockets, labeled by
model agents and corrected by adjudication) is what the pipeline is scored
against; [IMPROVING.md](IMPROVING.md) describes it and its caveats. The
prototype's 76 hand-checked dockets in the old project's `reference/` are
history: labeled in the prototype's own format and not used here.
Held-back dockets must stay out of development.

## What's in the old project, for reference

Read these for understanding only. Don't copy them.

| Path in `~/src/court-appeals-analysis` | Why you'd look |
|---|---|
| `in/` | The raw listing snapshot and the PDFs stored by hash, which this project will reuse when the user says so |
| `steps/fetch/vtec-environmental.py` | How the listing is crawled politely |
| `steps/text/` | Native text, the ink check, OCR and selection, with their thresholds |
| `steps/cases/group/docket-headings.py` | The docket-heading rules that PIPELINE.md describes, with the edge cases they handle |
| `docs/question-pipeline.html` | The interactive prototype of the extraction graph this design is based on |
| `analysis/` | The document-type and case-length analyses |
| `proposal.html` | The original research proposal and its view of what the decisions can and can't show |
| `reference/` | The labeled dockets and the old labeling guide, as history rather than rules |

Everything else there (the step and prompt libraries, the pipeline tags,
the lab and experiment records, the research server and the legacy-run
reproduction) solved problems this rewrite deliberately doesn't have.

## Settled decisions

- **Storage.** The pipeline's working store is SQLite (`data/appeals.sqlite`),
  in write-ahead-log mode so the dashboard can read during a run. Releases,
  which the public site and MCP server serve, are DuckDB files.
- **The reasoning model is not fixed.** DeepSeek Flash is in use for now;
  others will be tried by adding them in `providers/` and choosing them in
  `config.toml`.
- **Thresholds.** The gate thresholds and the long-context threshold are set in
  `config.toml`, against the answer key.
- **The answer key** was labeled by model agents and corrected by adjudication;
  [IMPROVING.md](IMPROVING.md) says how, and how passes are run and judged.
- **The corpus is rescanned only in the production run**, never while iterating.
- **The court's case index is a second, public source**, for dates only. Its
  filing date is preferred to the decisions'. Its closing date sits beside the
  first final decision and is only ever the latest a duration's end could be,
  so durations never include time at the Supreme Court.
- **Durations are ranges** (`days_min` to `days_max`), so uncertain dates are
  carried into any analysis rather than dropped. A final decision dated more
  than six months after the court closed the case is not taken as the end.

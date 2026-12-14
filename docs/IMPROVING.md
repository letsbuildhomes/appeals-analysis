# Improving the pipeline against the answer key

How improvement passes work: run the pipeline on the answer key's dockets, score it, judge the change, fix the
pipeline (or the key, or the definitions), and repeat. Read this before starting a pass; after one, report with the
post-experiment assessment below. Write findings as general rules, not as fixes for one docket.

## How a pass runs

The answer key's labels and texts live in `data/answer-keys/full-2026-10/` (not in git; see its `README.md`). The
scripts that read them are in `scripts/answer-key/`.

| Step | Command (from the repository root) | What it does |
|---|---|---|
| Run | `uv run appeals run --model live --dockets "<the 64>" --tag key` | The pipeline on the key's dockets. Scans and steps are cached, so only what changed is paid for; a facts-only change costs nothing. A change to the scan reruns every step. |
| Score | `uv run python scripts/answer-key/score.py <run> --load` | Loads the key into `reference_answers` and scores field by field, per item for per-group fields, development and held-back apart. Writes `disagreements-<run>.json`. |
| Compare | `uv run python scripts/answer-key/compare.py <before> <after> --change "<name>=<field>,<field>"` (one `--change` per change; `scope` stands for the scope fields) | Scores both runs against today's key and prints the verdict, the change table, scope movement and the ranked regressions for the assessment. Writes `compare-<before>-<after>.json`. |
| Noise | `uv run python scripts/answer-key/noise.py <run> <fresh-run>` | Two runs of the same pipeline (the second with `--fresh-steps`), compared answer by answer: flip rates by area, field and step. |
| Sort | `uv run python scripts/answer-key/classify.py <run>` | Splits disagreements into settled, scope-caused, convention and real. Writes `real-<run>.json`. |
| Adjudicate | only when the project owner asks; instructions in the key's `adjudication/instructions.md` | One Sonnet subagent per docket, on real disagreements only. Each verdict says who is right, the cause and why, with a page. |
| Apply | `uv run python scripts/answer-key/apply_adjudication.py <folder>` | Writes "pipeline" and "neither" verdicts into the key, marked `adjudicated`. |
| Check | `uv run python scripts/answer-key/check_labels.py labels` | Every label's shape, values against the codebook's types, the scope rule, and every quote on its page. |

### Judging a change

Run `compare.py` on the run before and the run after a change. It answers "better, worse or a wash, and by how
much" without adjudication:
- **One yardstick.** Both runs are scored against the key as it stands, so key corrections don't count.
- **Moves, not totals.** Each answer is fixed, broken, shifted (wrong to a different wrong) or unchanged; net is
  fixed minus broken. "Closed" is net as a share of the field's errors before.
- **Scope first.** A docket moving in or out of scope is listed by name. Field answers on a docket that either run
  has out of scope are left out of the field counts.
- **Units damp cascades.** One field on one docket is one unit, better or worse by its error count. The verdict uses
  net units, so one docket with twenty knock-on answers counts as a few units, not twenty.
- **Reviewed or not.** A break against a key answer an adjudicator or ruling set is strong evidence; one against an
  unreviewed answer may be a key error.
- **Unexpected movement.** Unchanged steps come from the cache, so an answer that moves although none of its inputs
  changed points to a bug.
- **Verdict** (development dockets only). It counts the fields the named changes target, plus every docket that
  moved into or out of scope; the untouched fields are the noise reading, named only if they move beyond the band
  (then look for a bug or a missed target). Net loss if more dockets moved wrongly than rightly or the counted net
  units fall below the band; net improvement if more moved rightly or they rise above it, noting any counted field
  below it; a wash otherwise. The band is ±8 units, set from reruns of an unchanged pipeline, which move the
  whole key by a few net units and dozens gross. A field's own move inside the band is noise too.
- **A full rerun is also a noise reading.** When the scan changes, every step reruns, so the fields no change
  targets show what chance alone does. Report them apart from the targeted fields.
- **Branches.** Some fields answer one chain of questions: a standard's level, result and condition; the ending
  fields; the condition challenges; the appellants and their lawyers. One wrong turn shows in all of them, so a
  regression is reported per branch (one chain on one docket), not per answer.
- **Severity**, as `compare.py` ranks it:
  - **high:** a docket moved into or out of scope wrongly; a branch of 5 or more wrong answers, including on a
    docket newly in scope; a break against a reviewed key answer;
  - **medium:** a branch of 2 to 4 broken answers, or any break in a field a change targeted;
  - **low:** a single break in a field no change targeted. Treat these as noise unless several share a cause.

### The post-experiment assessment

After every pass, report to the project owner in this form, in this order, before anything else about the pass.
Keep each part short; tables come from `compare.py`, the rest is your reading of the evidence.

1. **Headline.** One sentence: the verdict, net units against the band, the cost, and the two run IDs.
2. **Change table.** The development table from `compare.py`, one row per change plus the untouched (noise) row,
   and a sentence on what each row means. The held-back table goes under it, marked report-only.
3. **Scope movement.** Each docket that moved, whether rightly, and for a docket newly in scope how many answers
   came with it and which branches are wrong. A new docket with a wrong branch is a gain and a regression at once:
   say both ("a whole docket came into scope, but its arguments branch is wrong, 14 answers").
4. **Regressions.** Every high and medium row, most severe first, grouped where one cause covers several. For
   each: what broke and how many answers; the severity and why; the likely cause, with what you checked (the step's
   answer and quote, whether a gate let the step run, the scan's probabilities, whether the docket's inputs
   changed); and the proposed fix and what it would cost. Name the cause as one of: the change itself, rerun
   noise, a gate that kept a step from running, a definition gap (a question for the project owner), or a likely
   key error. Low rows get one line unless they share a cause.
5. **Noise.** What the untouched row shows, and whether the wash band still looks right.
6. **Decisions needed.** Definition questions for the project owner, each with a recommendation.
7. **Next.** The change you'd make next, and why.
8. **State.** What changed on disk, what is committed, and what wasn't done.

### Rules learned the hard way

- **Adjudicate only when the project owner asks.** Reviewing disagreements with subagents burns usage; report
  the scores and let the owner decide. When it runs, use Sonnet: Opus was thorough but expensive.
- **Don't re-review what is settled.** A disagreement an adjudicator already ruled on stays settled; the
  classifier skips it. Apply verdicts to the key instead of re-examining them.
- **Never rescan the corpus while iterating.** Passes run on the key's dockets only. The corpus is scanned again
  once, in the final pipeline run after iterating ends. Changing scan wording is fine during a pass: it rescans
  only the key's dockets, but it changes every step's cache key, so the pass becomes a full rerun.
- **Settle definitions before relabeling.** Definition questions go to the project owner with a recommendation.
  Write the answer into the step prompt (or the option meaning) that answers the field: a step reads only its own
  prompt, the options of the question it answers, and the system prompt, never codebook notes, a scan question's
  option meanings or the key's edge cases. `make_prompt.py` copies step prompts
  into the labeling prompt, so the labelers get it too; `edge_cases.md` is for labeler-only guidance.
- **Fix the key's consistency in code** where a codebook rule decides it (such as results "not decided" for a
  standard not decided), rather than with another agent pass.
- **Measure noise before judging small effects.** Rerunning the same pipeline moves dozens of units gross across
  the key. A field that sits at the same error count under several designs may be at its noise floor, or limited
  by its key.
- **Say what a step should do, not what it shouldn't.** Rules written as prohibitions ("never derive units from
  lots") lose to any number the decision states; an affirmative definition holds. Lists of exclusions grow with
  every case.
- **Steps that write long lists are expensive.** A step that writes many quoted items costs several times a
  yes/no step.
- **Check a fix on the cases it targets before judging the total.** A change can hit every target and still score
  a loss on a convention the key disagrees with itself on; settle the convention, then rescore.

## Building or extending the key

What worked when labeling, from the October 2026 grounds keys and this key:
- **Generate the labeling prompt from the codebook,** so the key and the pipeline can't drift apart. It copies the
  questions, options, notes and most step prompts; `edge_cases.md` adds labeler-only guidance and the owner's
  rulings, each of which must also be written into a step.
- **Probe, review once, then label the rest.** Label 8 to 10 dockets, have a stronger model review them, and
  revise the prompt once if any correction is major (one that moves scope, a level across a line that matters,
  or a decided value). One revision round was enough every time.
- **One subagent per docket,** reading only the prompt and that docket's text, so facts don't leak between
  dockets. Name each docket's siblings in its task. At most 20 subagents run at once; keep a queue.
- **A quote for every answer, checked in code,** with the same normalization as the pipeline. Quotes make
  reviews fast and settle most disagreements.
- **A `doubts` field.** Labelers use it honestly, and it predicts where the key is weakest.
- **Draw by stratum with a fixed seed,** and report hand-picked hard cases apart from the random draw. Dockets
  chosen because a scan flagged something bias the key toward that thing.
- **Leave out the longest texts,** and dockets that share a decision with one already drawn.

## The answer key

64 dockets drawn from the baseline scan (run `20261018-200655-2c93`) by stratum: sure in scope, the check band,
the near-miss band, the municipal dockets the scope gate stops (split by which scope answer stops them), and
non-municipal dockets with housing language. Fixed seed, one docket per shared decision, texts over 150k
characters left out. Every fourth docket in a stratum is held back: 13 in all.

- Labeled by Sonnet, one subagent per docket, from a prompt generated from the codebook (`make_prompt.py`, now
  `prompt-v6.md`) plus `edge_cases.md`.
- Corrected by two rounds of adjudication (Opus, then Sonnet), by targeted updates when definitions changed, and
  in code by the project owner's rulings.
- 21 dockets in scope by the rule. Every label passes the code check.
- **Held-back caveat:** 5 of the 13 held-back dockets (101-5-07, 223-10-08, 38-2-00, 54-5-15, 90-6-01) have
  been through adjudication, and 223-10-08 shaped a definition. Treat the other 8 as the clean held-back set,
  or draw fresh held-back dockets before relying on a held-back score.
- **Known key convention gap:** for kinds of permission, labelers often wrote "not stated" where the pipeline
  writes "no". The scripts treat this as a convention; decide which is right and fix one side.

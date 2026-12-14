# Changelog

## v0.0.3 (2026-12-14): subjective arguments, and fixes to scope, endings and stays

- A new topic, subjective arguments: for each of seven topics, whether a party argued a standard that calls for
  judgment (such as "compatible" or "undue"), and whether the court ruled on it. It is in the new
  `subjective_arguments` table and the `discretion_at_issue` and `discretion_decided` columns of `appeals`. The
  judgment-standard columns are unchanged.
- Lot-line and boundary adjustments that create no new building lot are now out of scope. With the fixes below,
  332 appeals are in scope, down from 337.
- How a case ended, the court's result, the dismissal basis and whether the outcome changed later are "not stated"
  when the decisions show no final decision. They had carried guesses for some unfinished cases.
- A stay counts only when the court itself ordered it, not an automatic stay under a statute or rule or a stay
  motion denied as moot.
- The appellant count is "not stated" when any appellant is a group of neighbors.
- More appeals have their proposed units and lots counted.
- Four appeals that had kept unchecked answers after a scope check (74-6-17, 195-9-07, 227-9-06 and 28-2-05) now
  have every answer checked against the decisions.
- Two decisions whose first page prints another case's docket number now belong to their real dockets.

## v0.0.2 (2026-10-19): a page for every appeal, and plain facts over MCP

- Breaking: the MCP `explain` tool and the `confidence` table are gone, `dockets` is now `all_dockets`, and query
  results name the release by `version` instead of its ID.
- `appeals` is the main table and holds only the appeals in scope; `documents` and `docket_links` cover those
  appeals. The `all_` tables hold every docket, for questions about the court's whole caseload.
- The MCP overview opens with how the data was made and how reliable it is, and describes the data without the
  pipeline's internal terms.
- Every appeal has a public page at `/appeals/<version>/<docket>`, with every fact in plain words, a timeline, the
  documents and each quoted passage opening the decision at its page. The MCP `docket` tool returns its address.
- A public landing page explains the data for readers new to courts, AI or data, and how to connect the MCP
  server to Claude, ChatGPT, Perplexity and other apps.
- The answers are the same as v0.0.1's.

## v0.0.1 (2026-10-19): the first release of the Vermont housing appeals data

- A dataset of every docket in the Vermont Environmental Division's published decisions, as of the court's
  October 19, 2026 listing: 1,736 dockets, 337 of them appeals of town decisions about new housing.
- For each appeal about new housing: the town's decision, who appealed and whether they had lawyers, the grounds
  argued, how the court heard and ended the case, how long it took, units and lots proposed and approved, stays
  and design changes the court imposed. Every answer drawn from a reasoning step carries a verified quote.
- Each release is frozen into its own files, with a data dictionary and its full provenance: the run, the
  pipeline, the models and the code.
- An MCP server at `https://data.letsbuildhomes.org/appeals/mcp`, open to anyone, so an AI assistant can
  describe, query and explain the data and read dockets with their quotes.
- A dashboard page (still a placeholder) and a read-only JSON API at the same site, both behind a shared password
  for now.

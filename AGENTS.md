# Instructions for agents

Read [docs/CONTEXT.md](docs/CONTEXT.md) before working here.

## How the user works

- **Questions get answers, not actions.** When the user asks how to do
  something or where a decision should live, answer in chat. Edit files, run
  pipelines or spend money only when asked directly.
- **Commit only when asked.**
- **Keep work inside this repository.** The old project is read-only
  reference.
- **Don't copy code or move data from the old project until the user asks.**
  The goal is a lean design, not a port. When a piece is carried over, rewrite
  it to fit here.
- **Write plainly.** Docs say what something does and why, in ordinary
  English.
- **Docs describe how things work, not results.** Scores, counts and run
  outcomes go in the chat, commit messages or release notes, never in a doc,
  where they go stale. Lab notebooks, exploratory write-ups and report helpers
  stay untracked.
- **Visuals are standalone HTML pages.** Serve them on `0.0.0.0` and share
  every link three ways, as clickable full URLs: http://localhost:PORT/,
  http://192.168.88.3:PORT/ (LAN) and http://ceramic:PORT/ (VPN). Which one
  works depends on the user's device and where they are.
- **Decisions about definitions are the user's.** Bring them a short question
  with a recommendation. Prefer questions about general rules over questions
  about individual cases: rules fitted to the reference cases were a main
  failure of the prototype.

## Secrets

`.env` holds the API keys. Never read, print, search, copy or source it, and
never print the environment (`env`, `printenv`, `set`). The code loads `.env`
itself whenever an `appeals` command runs, so nothing else needs it. To check
that keys are present, run `make doctor`, which reports only whether each key
is set. If a task seems to need a key's value, stop and ask the user.

## Improvement passes

After every pass against the answer key, report with the post-experiment assessment in
[docs/IMPROVING.md](docs/IMPROVING.md), in its order and format.

## Paid model runs

The API budget is small. Before any run that calls Jev or DeepSeek, say why it is
worth the money and what result would count as success, set before the run. Don't
rerun to see what happens. When results stop improving, decide whether the work is
usable as it is or should be dropped, and say which.

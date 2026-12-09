# Use agent-handover with Grok Build

This example wires `agent-handover` into Grok Build (xAI's coding agent CLI,
`grok`) so a session resumes exactly where the previous one stopped — even if
the previous handover crashed halfway.

Grok Build reads `AGENTS.md` project rules (the same mechanism as Codex CLI and
OpenCode), so this adapter shares its block and installer with those adapters —
only the example path and engine tag differ.

## 1. Install

```bash
pip install agent-handover
```

## 2. Add the bootstrap block to your repo's `AGENTS.md`

Grok loads `AGENTS.md` from the repo root down to the working directory (deeper
files take precedence) plus a global `~/.grok/AGENTS.md`. Project rules load at
startup only in a trusted folder (grant trust interactively once, or pass
`--trust`). Install the handover block (idempotent — safe to re-run, preserves
your other rules):

```python
from agent_handover.adapters.grok import install_agents_md
install_agents_md("AGENTS.md")
```

This inserts the block shown in [`AGENTS.md`](./AGENTS.md): at session start
Grok runs `agent-handover check`; on exit `1` it finishes the interrupted
handover before doing new work.

## 3. Write a handover at the end of each session

```bash
python examples/grok-build/end_of_session.py "what happened this session"
# local only (no git push):
AH_PUSH=0 python examples/grok-build/end_of_session.py "wip: parser refactor"
```

Or let Grok do it non-interactively at the end of a scripted run:

```bash
grok -p --always-approve \
  "This session is ending. Run the end-of-session handover described in AGENTS.md, local only (set AH_PUSH=0), with the note: 'Wrote the changelog draft.'"
```

Under the hood ([`end_of_session.py`](./end_of_session.py)) this calls
`build_grok_handover_engine(...)`, which writes a Layer-1 session note and
the Layer-2 `current-state.md`, then publishes `memory/` via git — each step
checkpointed, with the `PAUSE` file honored as a kill-switch.

## Verified

2026-12-09, Grok Build `grok 1.0.106`, in a fresh throwaway git repo with
synthetic data only:

1. `install_agents_md("AGENTS.md")` → block installed; then
   `AH_PUSH=0 python examples/grok-build/end_of_session.py "Last session: the project codename is amber-kestrel-NNNN. Next: write the changelog."`
   → `handover steps executed: session_note, current_state, publish`.
2. `grok -p "What did the previous handover say? What is the project codename? Answer with the codename."`
   → Grok answered with the exact random codename and "next: changelog" (match).
3. `grok -p --always-approve "This session is ending. Run the end-of-session handover described in AGENTS.md, local only (set AH_PUSH=0), ..."`
   → Grok ran `examples/grok-build/end_of_session.py` (exit 0); the checkpoint's
   `finished_at` advanced, `current-state.md` and the day's `grok-<date>.md`
   note now hold the new note, and `agent-handover check` returns `2` (clean).

Note: a passphrase-style wording ("release passphrase") made Grok decline to
quote the value, so the check uses a neutral "project codename".

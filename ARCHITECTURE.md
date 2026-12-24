# Architecture

Think of a small construction office. One manager plans the week. Four people do one job each. One checks letters before they leave. A clerk with a rule book stands at the door, and nothing passes without the clerk. The clerk is **code, not AI**.

<!-- auto:agents -->
| Agent | Job | Woken by | May propose |
|---|---|---|---|
| conversation | Reads each reply, remembers what was said, answers truthfully, and moves the team to a call, a pilot or a clean end | mail.received | send_email, book_call, place_order, ask_owner, remember, opt_out, forget, set_stage, schedule, add_contact |
| lead | Plans the week toward the owner's goal, sets the order of work, forecasts, and reports to the owner | week.started | forecast, report |
| outreach | Writes first emails and follow-ups from approved templates | outreach.due, followup.due | send_email, schedule |
| pilot-delivery | Tells the customer what happens with their pilot, after the owner approved it | order.status_changed | send_email, ask_owner |
| research | Reads the public profile of a new team and decides if a product fits, and who to write to | prospect.new | remember, set_stage, schedule |
| reviewer | A second pair of eyes. Checks a free-text email against the product's evidence before it may leave | the shared loop | nothing, it only judges |
<!-- /auto -->

## How work moves

```
event (reply, alarm, owner's answer) ─> events table ─> the agent whose entry lists this trigger
   ─> think ─> review ─> act ─> for each action:  check rules ─> [ask the owner, pause] ─> check again ─> do it once
```

Agents never call each other. They leave work in the database: research marks a team as "researched", and the next morning's heartbeat gives it to outreach. So a crash between two agents loses nothing. All agents run through **one loop** (`engine.py`). An agent is a YAML file: instructions, context recipe, model, triggers, allowed actions.

The lead agent sets the order of work (`focus`) and forecasts. It does not route each email with a model call: code does that from the triggers, because it is free and always the same.

## One agent or several?

| Choice | Reason | What it costs |
|---|---|---|
| **One** conversation agent for questions, prices, objections and booking | These share one history. If two agents answered the same person, they could promise different things | One long instruction |
| **Separate** outreach agent | It fills an approved template and never sees a price, so it cannot leak one | Its wording is less free |
| **Separate** reviewer | The writer does not see its own mistakes. The reviewer sees only the email and the evidence | One more small call for each free email |
| **Separate** research agent | It runs once for each team, needs no history, and works with the small model | None that we found |
| **No agent** for rules, opt-outs with clear words, prices, calendar | A rule must hold each time. Code does, a model does not | A new kind of check needs code |

To measure the split we also run `solo`: one big agent with all instructions, all sources, the large model and no second reader. Same cases, same rules in code.

<!-- auto:one-or-many -->
| Design | Cases passed every time | Tokens in, all cases once | USD, all cases once | Model | File |
|---|---|---|---|---|---|
| Team of 6 agents | 11 of 13 | 1078325 | 1.75 | claude-cli | `evals/results/v2-claude-cli-model-20261224-231633.json` |
| One big agent | 11 of 13 | 1160155 | 2.38 | claude-cli | `evals/results/solo-claude-cli-model-20261224-232731.json` |
<!-- /auto -->

**Our reading (25 December, 3 tries for each case).** Both designs passed the same 11 of 13 cases, so the split did not make the answers better. The team cost 27% less. It also took longer in total, because of the reviewer. The big agent read the 20 new replies slightly better (50 of 60 against 47 of 60), which is a small difference for 3 tries.

The comparison is not clean: the team uses the small model for four of its six agents, and the big agent uses the large model for everything. The lower cost may come from the models and not from the split. We keep the team because the outreach agent never sees a price and because a second reader checks free text. These are safety reasons, and this test did not prove them.

## How runs persist and resume

- `office.db` (SQLite) has events, actions, approvals, memory, messages and traces. LangGraph saves each step in `checkpoints.db`.
- **Exactly once:** each action has a fixed number before it starts. We write "sending", then send, then write "sent". After a crash we find "sending", and first ask the mailbox "do you have number X?". Only if not, we send.
- A saved model answer is used again after a crash, not paid for again.
- **Approvals** are rows, not memory of a program. A yes belongs to the exact words (a fingerprint). When the price changes, the old yes is void. After the pause all rules are checked again, so an opt-out during the wait wins.

## Policy tiers

`never` (no approval helps) > `wait` (the owner decides) > `later` (not at this hour) > `tell` (runs, owner is told) > `act`. The strictest rule that fits decides. No agent can change or skip it: `outward.py` is the only file that can send, and it asks `policy.py` twice, before the approval and right before the door. The kill switch is checked at the same place.

## How something new enters

| New | What you do | Code needed |
|---|---|---|
| Product | Add `registry/products/x.src.yaml`, run `scripts/pin_evidence.py` | None. `rule-check` runs through the same agents this way (eval `second-product`) |
| Owner rule | Add a line in `owner.yaml` with a known check | None (eval `new-rule-no-code`). A new kind of check is one small function |
| Agent | Add `registry/agents/x.yaml` with triggers and a recipe | The recipe needs none. A new kind of result needs one `act_x` function |

Each entry must fit its schema. A bad entry is refused and the old one stays (eval `bad-entry-refused`). Each change keeps the old version in `history/`.

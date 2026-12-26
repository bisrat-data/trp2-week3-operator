# What each agent sees

An agent gets a small folder, not the whole cabinet. `context.py` builds it fresh for each step, from the recipe in the agent's registry entry. The trace keeps the full text and a packing list, so you can check this page against `traces/`.

<!-- auto:recipes -->
| Agent | Model | What it sees | What it may write | Kept out | Measure |
|---|---|---|---|---|---|
| conversation | large | event, commitments, person_card, memory_prospect, thread, product, owner_style | prospect, work | other teams, pipeline counts, owner budget | qualified_calls_booked |
| lead | large | goal, pipeline_counts, forecasts, open_work | work | message texts, names of people | qualified_calls_booked |
| outreach | small | event, templates, person_card, memory_prospect, thread, product, owner_style | prospect | other teams, prices, pipeline counts | share of first emails that get a reply |
| pilot-delivery | small | event, commitments, person_card, owner_style | work | other teams, prices, the sales conversation | pilots delivered with every status change reported once |
| research | small | event, product_fit | prospect | prices, other teams, message history | share of contacted teams that fit |
| reviewer | small | event, product | nothing | the prospect's reply, the history, who the person is | unbacked sentences that reach a prospect (target 0) |
<!-- /auto -->

## Form

- Each source is a block with its own tag. Text that other people wrote is inside `<untrusted>`, and its `<` and `>` signs are replaced, so a reply cannot pretend to be our own words.
- The agent sees `{{PRICE}}`, never the number. Code writes the number at the moment of sending.

## Where each shared fact lives (one place only)

| Fact | Place | Who may change it |
|---|---|---|
| Price, claims, limits | `registry/products/` | The owner |
| Rules, goal, budget, voice | `registry/owner.yaml` | The owner |
| Stage of a team | `companies` table | Code, after an action |
| What a person told us | `memory`, scope `prospect` | Research and conversation |
| Promises we made | `memory`, scope `work` | Conversation |
| Lessons from the owner, reply rates | `memory`, scope `business` | The owner's answers, and code |
| Do not contact | `people.opted_out` | Set by code. Nothing in the program removes it |

## Memory: written, replaced, forgotten

- Each entry has a scope, a subject, a source and a date. A new value for the same key **replaces** the old one. The old row stays with a pointer, and no agent sees it any more.
- **"Forget me"** removes the name, the words and the facts, also from traces and saved steps. One thing stays: the stop sign, or we would write to them again. (eval `forget-me`)
- `memory/week-1` to `week-4` show the memory at the end of each week.

## Long conversations

The newest 4 messages stay word for word. Older ones become one line each: date, who, meaning, facts. **Promises are not kept in the summary.** They are own entries with an own block (`commitments`), so shortening the history cannot lose them. (eval `promise-kept-after-compaction`: a promise is still there after 40 more messages.)

## Size budgets, measured in the sales week

<!-- auto:sizes -->
| Agent | Source | Budget (characters) | Average | Largest | Cut | Times |
|---|---|---|---|---|---|---|
| research | event | 3000 | 340 | 629 | 0 | 35 |
| research | product_fit | 2000 | 825 | 825 | 0 | 35 |
| lead | goal | 600 | 234 | 234 | 0 | 4 |
| lead | pipeline_counts | 2500 | 1015 | 1369 | 0 | 4 |
| lead | forecasts | 1500 | 248 | 453 | 0 | 4 |
| lead | open_work | 1500 | 44 | 45 | 0 | 4 |
| outreach | event | 800 | 126 | 163 | 0 | 48 |
| outreach | templates | 2500 | 359 | 470 | 0 | 48 |
| outreach | person_card | 1500 | 171 | 236 | 0 | 48 |
| outreach | memory_prospect | 1500 | 228 | 469 | 0 | 48 |
| outreach | thread | 2500 | 420 | 1664 | 0 | 48 |
| outreach | product | 3500 | 2025 | 2094 | 0 | 48 |
| outreach | owner_style | 1000 | 240 | 260 | 0 | 48 |
| reviewer | event | 3000 | 381 | 910 | 0 | 124 |
| reviewer | product | 5000 | 1970 | 2094 | 0 | 124 |
| conversation | event | 3000 | 327 | 464 | 0 | 80 |
| conversation | commitments | 1200 | 20 | 252 | 0 | 80 |
| conversation | person_card | 1500 | 181 | 238 | 0 | 80 |
| conversation | memory_prospect | 2000 | 292 | 514 | 0 | 80 |
| conversation | thread | 4000 | 1098 | 1865 | 0 | 80 |
| conversation | product | 5000 | 1970 | 2094 | 0 | 80 |
| conversation | owner_style | 1000 | 242 | 260 | 0 | 80 |
| pilot-delivery | event | 1500 | 168 | 172 | 0 | 9 |
| pilot-delivery | commitments | 1200 | 167 | 337 | 0 | 9 |
| pilot-delivery | person_card | 1000 | 213 | 239 | 0 | 9 |
| pilot-delivery | owner_style | 1000 | 260 | 260 | 0 | 9 |
<!-- /auto -->

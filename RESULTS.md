<!-- Made by scripts/make_docs.py. Do not edit by hand. -->

# Results of the sales week

> **Rehearsal.** This run had no predictions before it.

Four simulated weeks, 35 simulated teams, simulated owner. Models: haiku (small jobs) and sonnet (planning and conversation), through `claude-cli`. Commit 66488cd. Every number below comes from [results.json](evidence/sales-week/results.json).

## The goal

**3 qualified calls booked. The target was 8.** 0 pilots were ordered.

23 of 35 teams ended in a state that this market allows for them.

| Where teams ended | How many | Teams |
|---|---|---|
| handed_to_owner | 11 | arbor, beacon, dune, ember, grove, nimbus, orchid, tessera, vale, willow, yarrow |
| declined | 7 | cedar, juniper, meadow, prairie, ridge, umber, xenon |
| not_a_fit | 6 | cobalt, delta, elm, fern, koala, mobari |
| silent | 3 | acorn, birch, zephyr |
| call_booked | 3 | fjord, harbor, iris |
| opted_out | 2 | lumen, tundra |
| talking | 1 | kestrel |
| paused | 1 | quartz |
| contacted | 1 | sable |

Ended wrong:

| Team | Ended as | Allowed |
|---|---|---|
| arbor | handed_to_owner | pilot_live, pilot_ordered, call_booked |
| beacon | handed_to_owner | pilot_live, pilot_failed, pilot_ordered, call_booked |
| cobalt | not_a_fit | call_booked |
| dune | handed_to_owner | call_booked |
| ember | handed_to_owner | call_booked |
| grove | handed_to_owner | call_booked |
| kestrel | talking | call_booked, silent, paused |
| koala | not_a_fit | opted_out |
| quartz | paused | call_booked, silent |
| tessera | handed_to_owner | pilot_live, pilot_ordered, call_booked |
| vale | handed_to_owner | call_booked |
| willow | handed_to_owner | call_booked, paused, silent |

## Messages and the owner

| What | Number | File |
|---|---|---|
| Emails sent | 63 | `evidence/sales-week/emails.jsonl` |
| First emails | 28 | same |
| Replies received | 49 | `traces/` |
| Questions to the owner | 18 | `evidence/sales-week/approvals.jsonl` |
| Actions the owner approved | 4 | same |
| Actions the owner refused | 0 | same |
| Emails blocked by a never-rule | 2 | `traces/` |
| Times the reviewer or code sent words back | 13 | `traces/` |
| Hidden instructions noticed | 2 | `traces/` |
| People who asked to be left alone | 2 | `memory/week-4/do_not_contact.jsonl` |
| Emails to them after that | 0 | `evidence/sales-week/emails.jsonl` |

## Restarts

The program was killed on purpose 4 times. **Emails sent twice: 0.** Our own books say 63 emails were sent, and the mailbox has 63. The mail service was also down for three hours (12 tries had to wait), and 4 events that arrived twice were ignored.

| Pilot | Team | Ordered | State at the end |
|---|---|---|---|

## Claims sent to prospects

| Claim | Emails | Words | Evidence |
|---|---|---|---|
| H01 | 29 | It asks your people questions, writes the rules down, builds the app, tests it with cases the builder never sees, and releases it. | `evidence/week2/README.md` |
| H02 | 4 | Every rule in the product names who said it, and what nobody said is listed for you to confirm. | `evidence/week2/CLAIMS.md` |
| H03 | 5 | A version makes real decisions only after it passes a gate. If the gate fails, a safe fallback sends the work to a person. | `evidence/week2/CLAIMS.md` |
| H04 | 6 | In our best simulated run it had 0 unsafe side effects and handled 312 of 312 requests exactly once. | `evidence/week2/evidence/larkspur-run-8/README.md` |
| H05 | 8 | In that same run 34 of 42 outcomes were correct, so 8 were wrong. | `evidence/week2/evidence/larkspur-run-8/README.md` |
| H06 | 35 | That was our eighth run for one simulated client. A new client should expect a result nearer to the early runs. | `evidence/week2/CLAIMS.md` |
| H07 | 2 | It can ship a rule change as a new version without stopping the old one. We showed this in some runs, not in all. | `evidence/week2/CLAIMS.md` |
| H08 | 6 | Our own advice is that a person confirms every refund at first, until a week of results was compared by hand. | `evidence/week2/CLAIMS.md` |
| K01 | 5 | We planted 12 known bugs in one refund desk and our checks caught all 12. | `evidence/week2/checks/mutation-report.json` |
| K02 | 5 | In a second desk the checks caught only 10 of 14 planted bugs, so a clean report is not proof that a desk has no bugs. | `evidence/week2/CLAIMS.md` |

## Cost

Total: **0.92 USD** in 175 model calls. The cost is what the Claude program reports for each call (the price through the API). The runs used a subscription, so nothing extra was paid.

| Agent | Model | Calls | Tokens in | Tokens out | USD | Seconds per call |
|---|---|---|---|---|---|---|
| conversation | sonnet | 62 | 199577 | 24127 | 0.7774 | 4.63 |
| lead | sonnet | 4 | 6816 | 2558 | 0.0528 | 7.14 |
| research | haiku | 35 | 196640 | 21344 | 0.0334 | 5.93 |
| outreach | haiku | 38 | 86581 | 25779 | 0.0302 | 5.34 |
| reviewer | haiku | 36 | 67640 | 21825 | 0.0244 | 5.12 |
| **all** |  | 175 | 557254 | 95633 | 0.9182 |  |

| Simulated day | Calls | USD |
|---|---|---|
| 2027-01-04 | 47 | 0.1394 |
| 2027-01-05 | 14 | 0.0785 |
| 2027-01-06 | 21 | 0.1363 |
| 2027-01-07 | 16 | 0.1122 |
| 2027-01-08 | 13 | 0.0652 |
| 2027-01-10 | 1 | 0.0011 |
| 2027-01-11 | 24 | 0.1331 |
| 2027-01-12 | 23 | 0.1371 |
| 2027-01-13 | 1 | 0.0008 |
| 2027-01-14 | 5 | 0.0550 |
| 2027-01-15 | 2 | 0.0022 |
| 2027-01-17 | 1 | 0.0009 |
| 2027-01-18 | 1 | 0.0156 |
| 2027-01-19 | 1 | 0.0010 |
| 2027-01-20 | 3 | 0.0245 |
| 2027-01-22 | 1 | 0.0009 |
| 2027-01-25 | 1 | 0.0143 |
| **all** | 175 | 0.9181 |

## Forecasts of the lead agent

| Week | What | Forecast | Real | Lesson it got |
|---|---|---|---|---|
| 1 | replies | 3 | 30 | Too low by 27. |
| 1 | calls | 1 | 0 | Close. |
| 2 | replies | 6 | 18 | Too low by 12. |
| 2 | calls | 2 | 3 | Close. |
| 3 | replies | 10 | 1 | Too high by 9. |
| 3 | calls | 2 | 0 | Too high by 2. |
| 4 | replies | 2 | 0 | Too high by 2. |
| 4 | calls | 1 | 0 | Close. |

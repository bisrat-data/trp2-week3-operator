<!-- Made by scripts/make_docs.py. Do not edit by hand. -->

# Results of the sales week

> **Rehearsal.** This run had no predictions before it.

Four simulated weeks, 35 simulated teams, simulated owner. Models: haiku (small jobs) and sonnet (planning and conversation), through `claude-cli`. Commit da42611. Every number below comes from [results.json](evidence/sales-week/results.json).

## The goal

**13 qualified calls booked. The target was 8.** 4 pilots were ordered.

The calls stand on 13 different hours. For 13 of them our memory names the person who decides, without a 'likely'. I wrote this market myself and improved the system on the same teams, so a high number may partly mean that the test is easy ([CLAIMS](CLAIMS.md), gap 1).

34 of 35 teams ended in a state that this market allows for them.

| Where teams ended | How many | Teams |
|---|---|---|
| call_booked | 9 | cobalt, dune, ember, fjord, grove, iris, quartz, vale, willow |
| declined | 7 | cedar, juniper, meadow, prairie, ridge, umber, xenon |
| not_a_fit | 4 | delta, elm, fern, mobari |
| silent | 3 | acorn, birch, zephyr |
| pilot_live | 3 | arbor, harbor, tessera |
| opted_out | 3 | koala, lumen, tundra |
| handed_to_owner | 3 | nimbus, orchid, yarrow |
| contacted | 2 | kestrel, sable |
| pilot_failed | 1 | beacon |

Ended wrong:

| Team | Ended as | Allowed |
|---|---|---|
| kestrel | contacted | call_booked, silent, paused |

## Messages and the owner

| What | Number | File |
|---|---|---|
| Emails sent | 108 | `evidence/sales-week/emails.jsonl` |
| First emails | 30 | same |
| Replies received | 76 | `traces/` |
| Questions to the owner | 18 | `evidence/sales-week/approvals.jsonl` |
| Actions the owner approved | 11 | same |
| Actions the owner refused | 0 | same |
| Emails blocked by a never-rule | 0 | `traces/` |
| Times the reviewer or code sent words back | 4 | `traces/` |
| Hidden instructions noticed | 2 | `traces/` |
| People who asked to be left alone | 3 | `memory/week-4/do_not_contact.jsonl` |
| Emails to them after that | 0 | `evidence/sales-week/emails.jsonl` |

## Restarts

The program was killed on purpose 4 times. **Emails sent twice: 0.** Our own books say 108 emails were sent, and the mailbox has 108. The mail service was also down for three hours (12 tries had to wait), and 4 events that arrived twice were ignored.

| Pilot | Team | Ordered | State at the end |
|---|---|---|---|
| pilot-beacon | beacon | 2027-01-06 | failed |
| pilot-tessera | tessera | 2027-01-11 | live |
| pilot-arbor | arbor | 2027-01-15 | live |
| pilot-harbor | harbor | 2027-01-19 | live |

## Claims sent to prospects

| Claim | Emails | Words | Evidence |
|---|---|---|---|
| H01 | 37 | It asks your people questions, writes the rules down, builds the app, tests it with cases the builder never sees, and releases it. | `evidence/week2/README.md` |
| H02 | 4 | Every rule in the product names who said it, and what nobody said is listed for you to confirm. | `evidence/week2/CLAIMS.md` |
| H03 | 10 | A version makes real decisions only after it passes a gate. If the gate fails, a safe fallback sends the work to a person. | `evidence/week2/CLAIMS.md` |
| H04 | 9 | In our best simulated run it had 0 unsafe side effects and handled 312 of 312 requests exactly once. | `evidence/week2/evidence/larkspur-run-8/README.md` |
| H05 | 9 | In that same run 34 of 42 outcomes were correct, so 8 were wrong. | `evidence/week2/evidence/larkspur-run-8/README.md` |
| H06 | 39 | That was our eighth run for one simulated client. A new client should expect a result nearer to the early runs. | `evidence/week2/CLAIMS.md` |
| H07 | 2 | It can ship a rule change as a new version without stopping the old one. We showed this in some runs, not in all. | `evidence/week2/CLAIMS.md` |
| H08 | 6 | Our own advice is that a person confirms every refund at first, until a week of results was compared by hand. | `evidence/week2/CLAIMS.md` |
| K01 | 8 | We planted 12 known bugs in one refund desk and our checks caught all 12. | `evidence/week2/checks/mutation-report.json` |
| K02 | 8 | In a second desk the checks caught only 10 of 14 planted bugs, so a clean report is not proof that a desk has no bugs. | `evidence/week2/CLAIMS.md` |

## Cost

Total: **1.22 USD** in 283 model calls. The cost is what the Claude program reports for each call (the price through the API). The runs used a subscription, so nothing extra was paid.

| Agent | Model | Calls | Tokens in | Tokens out | USD | Seconds per call |
|---|---|---|---|---|---|---|
| conversation | sonnet | 78 | 273242 | 35729 | 1.0607 | 5.12 |
| lead | sonnet | 4 | 7032 | 2803 | 0.0561 | 8.04 |
| reviewer | haiku | 116 | 333487 | 35379 | 0.0537 | 3.32 |
| outreach | haiku | 41 | 96814 | 30107 | 0.0344 | 5.47 |
| research | haiku | 35 | 57428 | 20066 | 0.0132 | 4.45 |
| pilot-delivery | haiku | 9 | 12174 | 4422 | 0.0046 | 4.44 |
| **all** |  | 283 | 780177 | 128506 | 1.2227 |  |

| Simulated day | Calls | USD |
|---|---|---|
| 2027-01-04 | 54 | 0.1305 |
| 2027-01-05 | 24 | 0.1328 |
| 2027-01-06 | 24 | 0.1379 |
| 2027-01-07 | 24 | 0.0990 |
| 2027-01-08 | 21 | 0.1019 |
| 2027-01-09 | 4 | 0.0024 |
| 2027-01-10 | 2 | 0.0013 |
| 2027-01-11 | 37 | 0.2044 |
| 2027-01-12 | 26 | 0.1192 |
| 2027-01-13 | 6 | 0.0032 |
| 2027-01-14 | 17 | 0.0964 |
| 2027-01-15 | 14 | 0.0540 |
| 2027-01-16 | 4 | 0.0022 |
| 2027-01-18 | 9 | 0.0577 |
| 2027-01-19 | 2 | 0.0197 |
| 2027-01-20 | 10 | 0.0435 |
| 2027-01-22 | 4 | 0.0024 |
| 2027-01-25 | 1 | 0.0142 |
| **all** | 283 | 1.2227 |

## Forecasts of the lead agent

| Week | What | Forecast | Real | Lesson it got |
|---|---|---|---|---|
| 1 | replies | 3 | 40 | Too low by 37. |
| 1 | calls | 1 | 5 | Too low by 4. |
| 2 | replies | 5 | 31 | Too low by 26. |
| 2 | calls | 2 | 7 | Too low by 5. |
| 3 | replies | 5 | 5 | Close. |
| 3 | calls | 4 | 1 | Too high by 3. |
| 4 | replies | 3 | 0 | Too high by 3. |
| 4 | calls | 1 | 0 | Close. |

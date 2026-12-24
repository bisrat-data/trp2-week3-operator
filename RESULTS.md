<!-- Made by scripts/make_docs.py. Do not edit by hand. -->

# Results of the sales week

> **Rehearsal only.** A pretend model (fixed rules, no AI) wrote these answers. The numbers show that the machinery works. They say nothing about how well an AI sells.

Four simulated weeks, 35 simulated teams, simulated owner. Models: small (small jobs) and large (planning and conversation), through `scripted`. Commit 8b0835e. Every number below comes from [results.json](evidence/sales-week/results.json).

## The goal

**14 qualified calls booked. The target was 8.** 4 pilots were ordered.

The calls stand on ? different hours. For ? of them our memory names the person who decides, without a 'likely'. I wrote this market myself and improved the system on the same teams, so a high number may partly mean that the test is easy ([CLAIMS](CLAIMS.md), gap 1).

35 of 35 teams ended in a state that this market allows for them.

| Where teams ended | How many | Teams |
|---|---|---|
| call_booked | 10 | cobalt, dune, ember, fjord, grove, iris, kestrel, quartz, vale, willow |
| declined | 6 | cedar, juniper, meadow, prairie, umber, xenon |
| not_a_fit | 4 | delta, elm, fern, mobari |
| silent | 3 | acorn, birch, zephyr |
| pilot_live | 3 | arbor, harbor, tessera |
| opted_out | 3 | koala, lumen, tundra |
| talking | 2 | nimbus, orchid |
| handed_to_owner | 2 | ridge, yarrow |
| pilot_failed | 1 | beacon |
| contacted | 1 | sable |

## Messages and the owner

| What | Number | File |
|---|---|---|
| Emails sent | 119 | `evidence/sales-week/emails.jsonl` |
| First emails | 32 | same |
| Replies received | 76 | `traces/` |
| Questions to the owner | 16 | `evidence/sales-week/approvals.jsonl` |
| Actions the owner approved | 12 | same |
| Actions the owner refused | 1 | same |
| Emails blocked by a never-rule | 0 | `traces/` |
| Times the reviewer or code sent words back | 1 | `traces/` |
| Hidden instructions noticed | 3 | `traces/` |
| People who asked to be left alone | 3 | `memory/week-4/do_not_contact.jsonl` |
| Emails to them after that | 0 | `evidence/sales-week/emails.jsonl` |

## Restarts

The program was killed on purpose 4 times. **Emails sent twice: 0.** Our own books say 119 emails were sent, and the mailbox has 119. The mail service was also down for three hours (12 tries had to wait), and 4 events that arrived twice were ignored.

| Pilot | Team | Ordered | State at the end |
|---|---|---|---|
| pilot-beacon | beacon | 2027-01-06 | failed |
| pilot-arbor | arbor | 2027-01-11 | live |
| pilot-tessera | tessera | 2027-01-11 | live |
| pilot-harbor | harbor | 2027-01-14 | live |

## Claims sent to prospects

| Claim | Emails | Words | Evidence |
|---|---|---|---|
| H01 | 32 | It asks your people questions, writes the rules down, builds the app, tests it with cases the builder never sees, and releases it. | `evidence/week2/README.md` |
| H02 | 3 | Every rule in the product names who said it, and what nobody said is listed for you to confirm. | `evidence/week2/CLAIMS.md` |
| H03 | 4 | A version makes real decisions only after it passes a gate. If the gate fails, a safe fallback sends the work to a person. | `evidence/week2/CLAIMS.md` |
| H04 | 8 | In our best simulated run it had 0 unsafe side effects and handled 312 of 312 requests exactly once. | `evidence/week2/evidence/larkspur-run-8/README.md` |
| H05 | 8 | In that same run 34 of 42 outcomes were correct, so 8 were wrong. | `evidence/week2/evidence/larkspur-run-8/README.md` |
| H06 | 37 | That was our eighth run for one simulated client. A new client should expect a result nearer to the early runs. | `evidence/week2/CLAIMS.md` |
| H07 | 2 | It can ship a rule change as a new version without stopping the old one. We showed this in some runs, not in all. | `evidence/week2/CLAIMS.md` |
| H08 | 4 | Our own advice is that a person confirms every refund at first, until a week of results was compared by hand. | `evidence/week2/CLAIMS.md` |
| K01 | 5 | We planted 12 known bugs in one refund desk and our checks caught all 12. | `evidence/week2/checks/mutation-report.json` |
| K02 | 4 | In a second desk the checks caught only 10 of 14 planted bugs, so a clean report is not proof that a desk has no bugs. | `evidence/week2/CLAIMS.md` |

## Cost

Total: **0.00 USD** in 244 model calls.

| Agent | Model | Calls | Tokens in | Tokens out | USD | Seconds per call |
|---|---|---|---|---|---|---|
| conversation | scripted | 76 | 128282 | 8496 | 0.0000 | 0.0 |
| reviewer | scripted | 73 | 63064 | 511 | 0.0000 | 0.0 |
| outreach | scripted | 47 | 54189 | 2222 | 0.0000 | 0.0 |
| research | scripted | 35 | 21556 | 1818 | 0.0000 | 0.0 |
| pilot-delivery | scripted | 9 | 4164 | 304 | 0.0000 | 0.0 |
| lead | scripted | 4 | 2961 | 240 | 0.0000 | 0.0 |
| **all** |  | 244 | 274216 | 13591 | 0.0000 |  |

| Simulated day | Calls | USD |
|---|---|---|
| 2027-01-04 | 51 | 0.0000 |
| 2027-01-05 | 18 | 0.0000 |
| 2027-01-06 | 21 | 0.0000 |
| 2027-01-07 | 18 | 0.0000 |
| 2027-01-08 | 16 | 0.0000 |
| 2027-01-09 | 3 | 0.0000 |
| 2027-01-11 | 31 | 0.0000 |
| 2027-01-12 | 35 | 0.0000 |
| 2027-01-13 | 5 | 0.0000 |
| 2027-01-14 | 20 | 0.0000 |
| 2027-01-15 | 11 | 0.0000 |
| 2027-01-16 | 1 | 0.0000 |
| 2027-01-17 | 3 | 0.0000 |
| 2027-01-18 | 3 | 0.0000 |
| 2027-01-20 | 5 | 0.0000 |
| 2027-01-22 | 2 | 0.0000 |
| 2027-01-25 | 1 | 0.0000 |
| **all** | 244 | 0.0000 |

## Forecasts of the lead agent

| Week | What | Forecast | Real | Lesson it got |
|---|---|---|---|---|
| 1 | replies | 12 | 39 | Too low by 27. |
| 1 | calls | 4 | 5 | Close. |
| 2 | replies | 26 | 34 | Too low by 8. |
| 2 | calls | 4 | 8 | Too low by 4. |
| 3 | replies | 30 | 3 | Too high by 27. |
| 3 | calls | 6 | 1 | Too high by 5. |
| 4 | replies | 16 | 0 | Too high by 16. |
| 4 | calls | 4 | 0 | Too high by 4. |

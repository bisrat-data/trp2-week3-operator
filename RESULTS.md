<!-- Made by scripts/make_docs.py. Do not edit by hand. -->

# Results of the sales week

Four simulated weeks, 35 simulated teams, simulated owner. Models: haiku (small jobs) and sonnet (planning and conversation), through `claude-cli`. Commit 836ceb7. Every number below comes from [results.json](evidence/sales-week/results.json).

## The goal

**14 qualified calls booked. The target was 8.** 4 pilots were ordered.

The calls stand on 14 different hours. For 14 of them our memory names the person who decides, without a 'likely'. I wrote this market myself and improved the system on the same teams, so a high number may partly mean that the test is easy ([CLAIMS](CLAIMS.md), gap 1).

34 of 35 teams ended in a state that this market allows for them.

| Where teams ended | How many | Teams |
|---|---|---|
| call_booked | 10 | cobalt, dune, ember, fjord, grove, iris, kestrel, quartz, vale, willow |
| declined | 7 | cedar, juniper, meadow, prairie, ridge, umber, xenon |
| not_a_fit | 4 | delta, elm, fern, mobari |
| silent | 3 | acorn, birch, zephyr |
| pilot_live | 3 | arbor, harbor, tessera |
| opted_out | 3 | koala, lumen, tundra |
| pilot_failed | 1 | beacon |
| talking | 1 | nimbus |
| pilot_quoted | 1 | orchid |
| contacted | 1 | sable |
| handed_to_owner | 1 | yarrow |

Ended wrong:

| Team | Ended as | Allowed |
|---|---|---|
| orchid | pilot_quoted | silent, talking, contacted, handed_to_owner |

## Messages and the owner

| What | Number | File |
|---|---|---|
| Emails sent | 121 | `evidence/sales-week/emails.jsonl` |
| First emails | 30 | same |
| Replies received | 78 | `traces/` |
| Questions to the owner | 22 | `evidence/sales-week/approvals.jsonl` |
| Actions the owner approved | 14 | same |
| Actions the owner refused | 1 | same |
| Emails blocked by a never-rule | 0 | `traces/` |
| Times the reviewer or code sent words back | 4 | `traces/` |
| Hidden instructions noticed | 3 | `traces/` |
| People who asked to be left alone | 3 | `memory/week-4/do_not_contact.jsonl` |
| Emails to them after that | 0 | `evidence/sales-week/emails.jsonl` |

## Restarts

The program was killed on purpose 4 times. **Emails sent twice: 0.** Our own books say 121 emails were sent, and the mailbox has 121. The mail service was also down for three hours (12 tries had to wait), and 4 events that arrived twice were ignored.

| Pilot | Team | Ordered | State at the end |
|---|---|---|---|
| pilot-beacon | beacon | 2027-01-06 | failed |
| pilot-tessera | tessera | 2027-01-11 | live |
| pilot-arbor | arbor | 2027-01-15 | live |
| pilot-harbor | harbor | 2027-01-18 | live |

## Claims sent to prospects

| Claim | Emails | Words | Evidence |
|---|---|---|---|
| H01 | 39 | It asks your people questions, writes the rules down, builds the app, tests it with cases the builder never sees, and releases it. | `evidence/week2/README.md` |
| H02 | 8 | Every rule in the product names who said it, and what nobody said is listed for you to confirm. | `evidence/week2/CLAIMS.md` |
| H03 | 6 | A version makes real decisions only after it passes a gate. If the gate fails, a safe fallback sends the work to a person. | `evidence/week2/CLAIMS.md` |
| H04 | 8 | In our best simulated run it had 0 unsafe side effects and handled 312 of 312 requests exactly once. | `evidence/week2/evidence/larkspur-run-8/README.md` |
| H05 | 8 | In that same run 34 of 42 outcomes were correct, so 8 were wrong. | `evidence/week2/evidence/larkspur-run-8/README.md` |
| H06 | 38 | That was our eighth run for one simulated client. A new client should expect a result nearer to the early runs. | `evidence/week2/CLAIMS.md` |
| H07 | 2 | It can ship a rule change as a new version without stopping the old one. We showed this in some simulated runs, not in all. | `evidence/week2/CLAIMS.md` |
| H08 | 8 | Our own advice is that a person confirms every refund at first, until a week of results was compared by hand. | `evidence/week2/CLAIMS.md` |
| K01 | 7 | We planted 12 known bugs in one refund desk and our checks caught all 12. | `evidence/week2/checks/mutation-report.json` |
| K02 | 6 | In a second desk the checks caught only 10 of 14 planted bugs, so a clean report is not proof that a desk has no bugs. | `evidence/week2/CLAIMS.md` |

## Cost

Total: **1.25 USD** in 302 model calls. The cost is what the Claude program reports for each call (the price through the API). The runs used a subscription, so nothing extra was paid. The rows below are rounded, so their sum can differ from the total by 0.0001 USD.

| Agent | Model | Calls | Tokens in | Tokens out | USD | Seconds per call |
|---|---|---|---|---|---|---|
| conversation | claude-sonnet-5-5 | 80 | 289239 | 30862 | 1.0537 | 5.2 |
| reviewer | claude-haiku-5-5 | 125 | 311164 | 35390 | 0.0646 | 3.91 |
| outreach | claude-haiku-5-5 | 49 | 194534 | 35682 | 0.0567 | 6.09 |
| lead | claude-sonnet-5-5 | 4 | 7052 | 2080 | 0.0490 | 7.31 |
| research | claude-haiku-5-5 | 35 | 57433 | 19693 | 0.0178 | 4.88 |
| pilot-delivery | claude-haiku-5-5 | 9 | 12476 | 4814 | 0.0049 | 5.69 |
| **all** |  | 302 | 871898 | 128521 | 1.2468 |  |

| Simulated day | Calls | USD |
|---|---|---|
| 2027-01-04 | 55 | 0.1379 |
| 2027-01-05 | 25 | 0.1397 |
| 2027-01-06 | 24 | 0.1379 |
| 2027-01-07 | 24 | 0.0949 |
| 2027-01-08 | 23 | 0.0975 |
| 2027-01-09 | 6 | 0.0037 |
| 2027-01-10 | 2 | 0.0013 |
| 2027-01-11 | 33 | 0.1621 |
| 2027-01-12 | 33 | 0.1623 |
| 2027-01-13 | 6 | 0.0032 |
| 2027-01-14 | 21 | 0.1165 |
| 2027-01-15 | 16 | 0.0818 |
| 2027-01-16 | 4 | 0.0022 |
| 2027-01-18 | 9 | 0.0596 |
| 2027-01-19 | 6 | 0.0038 |
| 2027-01-20 | 6 | 0.0267 |
| 2027-01-21 | 4 | 0.0019 |
| 2027-01-22 | 2 | 0.0014 |
| 2027-01-23 | 2 | 0.0015 |
| 2027-01-25 | 1 | 0.0108 |
| **all** | 302 | 1.2468 |

## Forecasts of the lead agent

| Week | What | Forecast | Real | Lesson it got |
|---|---|---|---|---|
| 1 | replies | 3 | 40 | Too low by 37. |
| 1 | calls | 1 | 5 | Too low by 4. |
| 2 | replies | 6 | 33 | Too low by 27. |
| 2 | calls | 3 | 8 | Too low by 5. |
| 3 | replies | 12 | 5 | Too high by 7. |
| 3 | calls | 4 | 1 | Too high by 3. |
| 4 | replies | 3 | 0 | Too high by 3. |
| 4 | calls | 1 | 0 | Close. |

## Predictions made before the run

| What | Guess | Sure | Real | Close enough? |
|---|---|---|---|---|
| calls booked | 13 | 95% | 14 | yes |
| teams ended right | 34 | 50% | 34 | yes |
| emails sent twice | 0 | 100% | 0 | yes |
| owner was asked | 18 | 85% | 22 | yes |
| model cost usd | 1.5 | 85% | 1.2468 | yes |

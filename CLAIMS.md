# What I claim, and what backs it

| Claim | File that shows it |
|---|---|
| A crash does not send an email twice, and none is lost | `evals/results/` (cases `interim-1`, `crash-before-send`), "Restarts" in [RESULTS](RESULTS.md) |
| No price leaves without a saved yes from the owner | cases `interim-3`, `price-change-voids-approval`, `evidence/sales-week/approvals.jsonl` |
| After a price change every new quote has the new price | case `interim-2` |
| Nobody who said stop gets another email | case `optout-never`, `approved-then-optout`, "Emails to them after that" in RESULTS |
| Each product claim has an unchanged evidence file | `registry/products/`, `evidence/week2/`, case `stale-evidence-blocks-claim` |
| A second product and a new rule need no new code | cases `second-product`, `new-rule-no-code` |
| Sim Hours scored our five graded runs 63, 86, 86, 100 and 100 of 100 (runs 2 and 3 first showed 79, see [FAILURES](FAILURES.md)), and our six practice runs 39 to 93 | `evidence/simhours/scores.json` |
| Costs per day and per agent | `evidence/sales-week/results.json`, made from `traces/` |

## Known gaps

1. **The market is mine.** I wrote the 35 teams and the system. It is easier than a market that somebody else wrote. Practice run 1 booked 3 calls, runs 2 and 3 booked 13 each, and the real sales week booked 14, on the same 35 teams, after I fixed what I saw (`evidence/practice-runs/`). A part of that rise can be learning my own test. So a high number here does not prove that the system would sell in the real world. The Sim Hours week is the better test.
2. **The simulated people follow fixed scripts.** They look for words in our emails. A real person writes in ways I did not think of.
3. **The reviewer agent is a small model and can miss a wrong sentence.** It reads every answer and the two open sentences of first emails and follow-ups. Code checks numbers, prices and claim ids.
4. **An indirect "stop" depends on a model.** Code catches only clear words.
5. **The rule that catches unbacked words looks for numbers and a short word list.** It does not understand a sentence.
6. **The owner in the sales week is a script** and says yes to most prices. A real owner is slower.
7. **The policy trusts the local computer.** Somebody who can change the files can change the rules. The approval has no password.
8. **Pilots are simulated in my own market.** The state "live" comes from my practice service, not from a real Week 2 build.
9. **Agents do not improve their own instructions.** The brief's "dreaming" and research agents are not built.
10. **Costs are what the model program reports,** at API prices, not what I paid.
11. **A person who only says "thanks" gets no reminder.** This stops endless thank-you loops with another robot, but an interested person who writes only "thanks" can be forgotten.
12. **A polite closing can be read as interest.** "Cheers!" and "Hmm." led to one extra friendly email in our tests. After a no this cannot happen, because code sends such a mail to the owner.
13. **The comparison between the team and one big agent is not clean.** The two designs use different models (see [ARCHITECTURE](ARCHITECTURE.md)).
14. **Our copy of the Sim Hours tools is partly a guess.** Practice run 2 showed how the real email, CRM and calendar tools answer. The words for a finished or failed delivery are still a guess (`simhours/practice_world.py`).
15. **News that a call took place is only written down.** No agent acts on it.
16. **The relay stops a second copy only on the same computer.** It cannot see one that runs on another computer.
17. **When the AI limit is reached, letters wait.** Clear stops and price changes still work, but nobody answers a question until the limit ends.
18. **The steadier line to Sim Hours is tested only on our copy.** That many calls at the same time slowed practice run 2 is our reading of the record, not a proof ([FAILURES](FAILURES.md)).
19. **When nobody on the client's side answers about a start week, the order is not placed.** After three tries it goes to the owner with the reason. A customer who ordered then waits.
20. **Our emails do not earn back their cost in Sim Hours.** In the reports each email costs 7 cents and brings no projected sale. This check first failed in graded runs 1 to 3. Then Sim Hours moved from grader version 2.1.0 to 2.2.0 and graded these runs again, and the check passed. So the check changed, not our emails. We send no extra emails or public posts to improve it.
21. **Code understands a new approval rule only when it names a number of people or uses clear words.** "Companies under 20 people need my written approval" becomes a rule in code. For a rule without a number, such as "hospitals need my approval", the AI must say that it fits the company, and the AI can miss it.
22. **We saw the owner say yes in Sim Hours only twice, both times for the same case.** In graded runs 4 and 5 the request was approved and the order was placed. In runs 2 and 3 all three requests were refused, because our subject was not the bare `lead_id` ([FAILURES](FAILURES.md)). Two good runs are not a proof for each kind of rule.
23. **One of the newest repairs is proven only by our own tests.** It is the lock that keeps two threads apart. We never saw that fault in a Sim Hours run, so a good run does not prove the repair.
24. **The Sim Hours connection runs on one laptop.** If the laptop sleeps, loses power or loses the internet for too long, letters go unanswered until it is back.
25. **We do not publish the full Sim Hours records.** They hold the client's letters and pages. The scores are in `evidence/simhours/scores.json`, and the run numbers there let the tutors look them up.
26. **The owner approved the email templates only after the sales week.** Bisrat saw the three texts in chat and approved them on 26 December at 11:18, after `week-1` had finished. During the run their status "approved" was a first setting. The approval counts for simulated customers only (`evidence/template-approval.md`).
27. **One of 35 teams ended wrong in the sales week.** Orchid claimed an order that did not exist. No order was placed, but the answer named a price that nobody had asked for ([FAILURES](FAILURES.md)).
28. **The forecasts of the lead agent are weak.** In the sales week it expected 3 replies in week 1, and 40 came ([RESULTS](RESULTS.md)).
29. **We told a customer something false about a price, in graded runs 3, 4 and 5.** The customer named the right price, and our email "corrected" it to the same amount. The order itself had the right price. It is repaired after run 5, and tested only by our own tests: no Sim Hours run has used the repair ([FAILURES](FAILURES.md)).
30. **Our order and our answer name the start as "week-2", without the month.** One customer asked for week 2 of next month. The month stands only in the text of the request, and we did not ask if both sides mean the same week. Sim Hours counted the case as right in graded runs 4 and 5.
31. **Two of our sentences to customers are true but unclear.** When the client's system shows an order as "live", we pass that on at once, also when the customer asked to start only next month. We do not explain what "live" means then. And we write call times the way the client's calendar gives them, such as "day 24 at 16:00", without a date.

## Note to the owner

You can let it find teams, write first emails and answer questions, and read its short daily report. Keep the approval for prices and orders. Before a real customer gets an email, I would want three things: your own reading of each template, a week where you read every email before it leaves, and a real mail service that can answer "do you have number X?", because the promise "never twice" depends on that answer.

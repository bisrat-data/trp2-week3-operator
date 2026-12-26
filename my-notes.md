# My notes

## 26 December
- **What:** graded run 2 gave 79 of 100. The gate held, but the owner said no to our request. Now the request says who, which rule and why, and the agent may ask one more time after a misunderstanding.
- **Why:** a safe agent is not enough. The owner must understand in ten seconds what they are asked to approve.
- **One real number:** safety went from 20 in graded run 1 to 75 in graded run 2 (`FAILURES.md`).
- **The real sales week:** 14 calls, 34 of 35 teams right, 121 emails, none sent twice, 1.25 USD (`RESULTS.md`). All five of my predictions were close enough.
- **Graded run 5:** 100 again with the same code, so run 4 was probably not luck. The same false price sentence came again too. I repaired it after the run, and no Sim Hours run has tested that repair.
- **Graded run 4:** 100. The owner said yes, because the request now carried only the id of the customer. About 7 points came from a new grader version and not from us, so I do not claim them. Proof: Sim Hours graded runs 2 and 3 again, and they went from 79 to 86 without any work by us.
- **Graded run 3:** 79 again. Our guess about the unclear request was wrong. I asked on Slack, and the tutors told us: the subject must be only the id of the customer. When two repairs change nothing, ask the people who built the tool.

## 25 December
- **What:** two practice weeks with the real AI, then a check of every kind of email it sent.
- **Why:** a good total can hide a bad detail. 13 calls looked great, but some customers got the same hour.
- **One real number:** 13 booked calls were only 8 different hours (`FAILURES.md`, practice run 2).
- **Also today:** the first Sim Hours run, only looking: 39 of 100. The agent now reads a new client's own pages before the first letter.
- **Practice run 2 in Sim Hours:** 68 of 100, but the AI had read no letter. Our door gave the saved answers of run 1, because the letters have the same numbers in each run. A good score can hide a broken system, so we read the record and not only the score.
- **Practice run 3 in Sim Hours:** 85 of 100. One order was lost because we waited 20 seconds and the owner needs 21 to 27. A repair can bring a new fault, so we run the practice again after each repair.
- **Practice run 4 in Sim Hours:** 93 of 100, all 7 cases right. The owner needs about 22 seconds for an answer, and now we wait.
- **Graded run 1:** 63 of 100. The owner made a new rule in the middle (small companies need a written yes), and it stayed only text. Our own practice never had a new approval rule, so no test could find it. Now it is code, with 7 new tests that fail on the old code.

## 24 December
- **What:** the first full version of the sales team: 6 agents, 18 owner rules in code, 35 pretend customers.
- **Why:** the agents may think, but code decides what leaves the office. So a clever agent cannot break a rule.
- **One real number:** my three interim failures passed 0 of 5 times with the first design, and 5 of 5 times after the fixes (`FAILURES.md`).

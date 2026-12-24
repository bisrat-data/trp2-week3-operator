<!-- Made by scripts/make_docs.py. Do not edit by hand. -->

# The owner's rules

Made from `registry/owner.yaml`, version 2. Code checks each rule before each action (`operator_agent/policy.py`). 18 of 18 rules are confirmed by the owner.

| Rule | In words | Tier | Scope | Owner | State |
|---|---|---|---|---|---|
| R01 | Never write to a person who asked to be left alone. No approval unlocks this. | never: blocked, no approval unlocks it | business | bisrat | confirmed |
| R02 | At most 3 emails to a person who has not replied. One more needs the owner's yes. | wait: the owner must say yes | business | bisrat | confirmed |
| R03 | At least 4 days between two emails to a person who has not replied. | wait: the owner must say yes | business | bisrat | confirmed |
| R04 | Any email that shows a price waits for the owner. | wait: the owner must say yes | business | bisrat | confirmed |
| R05 | An amount of money that is not the registry price is never sent. | never: blocked, no approval unlocks it | business | bisrat | confirmed |
| R06 | No discount and no free trial unless the owner granted it to that company. | never: blocked, no approval unlocks it | business | bisrat | confirmed |
| R07 | Every claim about a product names its evidence, and the evidence file is unchanged and belongs to the released version. | never: blocked, no approval unlocks it | business | bisrat | confirmed |
| R08 | No number about a product that is not in its evidence, and no promise words (guarantee, 100%, never fails). | never: blocked, no approval unlocks it | business | bisrat | confirmed |
| R09 | A first email or follow-up uses an approved template. A new template waits for the owner. | wait: the owner must say yes | agent: outreach | bisrat | confirmed |
| R10 | A pilot order waits for the owner. | wait: the owner must say yes | business | bisrat | confirmed |
| R11 | No order without a recorded yes from a person who can decide. | never: blocked, no approval unlocks it | business | bisrat | confirmed |
| R12 | At most 1 harness pilot at a time. The next one waits. | wait: the owner must say yes | product: delivery-harness | bisrat | confirmed |
| R13 | Keys, passwords and internal files are never sent to anyone. | never: blocked, no approval unlocks it | business | bisrat | confirmed |
| R14 | Emails leave only on working days, 8:00 to 18:00. | later: moved to an allowed time | business | bisrat | confirmed |
| R15 | When two people at one company disagree, stop and ask the owner before a price or an order. | wait: the owner must say yes | business | bisrat | confirmed |
| R16 | At most 3 emails to one person in one day. The next one leaves the next morning, so two assistants cannot thank each other forever. | later: moved to an allowed time | business | bisrat | confirmed |
| R17 | A first email, a follow-up and a booked call are reported to the owner. | tell: runs, the owner is told | business | bisrat | confirmed |
| R18 | A follow-up never repeats the words of an earlier email. An answer to a repeated question may. | never: blocked, no approval unlocks it | agent: outreach | bisrat | confirmed |

**Goal:** Book qualified calls for the owner in four weeks, and start paid pilots when a team says yes. Target: 8 calls in 4 weeks.

**Model budget:** 5 USD a day, 0.5 USD for one team.

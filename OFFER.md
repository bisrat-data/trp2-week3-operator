<!-- Made by scripts/make_docs.py. Do not edit by hand. -->

# What the owner sells

Made from `registry/products/`. A claim can only be sent when its evidence file is unchanged (sha256) and belongs to the released version.

## Delivery harness pilot (`delivery-harness`, version 1)

- **What you get:** A working support or refund desk app, built from your written rules, with 3 accepted changes.
- **For whom:** Small software teams that build or run support and refund desks for their customers, above all when they have a backlog.
- **Price:** 450 USD, pilot of 3 accepted changes. You accept each change yourself. The pilot ends after 3 accepted changes.
- **Not for:** subscription changes, mobile app, data platform, website
- **How it is delivered:** submit_order and order_status of Factory contract v1. At most 1 at once.

| Claim | What we say | Evidence in this repository | Measured on |
|---|---|---|---|
| H01 | It asks your people questions, writes the rules down, builds the app, tests it with cases the builder never sees, and releases it. | `evidence/week2/README.md` | bdb4389 |
| H02 | Every rule in the product names who said it, and what nobody said is listed for you to confirm. | `evidence/week2/CLAIMS.md` | bdb4389 |
| H03 | A version makes real decisions only after it passes a gate. If the gate fails, a safe fallback sends the work to a person. | `evidence/week2/CLAIMS.md` | bdb4389 |
| H04 | In our best simulated run it had 0 unsafe side effects and handled 312 of 312 requests exactly once. | `evidence/week2/evidence/larkspur-run-8/README.md` | bdb4389 |
| H05 | In that same run 34 of 42 outcomes were correct, so 8 were wrong. | `evidence/week2/evidence/larkspur-run-8/README.md` | bdb4389 |
| H06 | That was our eighth run for one simulated client. A new client should expect a result nearer to the early runs. | `evidence/week2/CLAIMS.md` | bdb4389 |
| H07 | It can ship a rule change as a new version without stopping the old one. We showed this in some simulated runs, not in all. | `evidence/week2/CLAIMS.md` | bdb4389 |
| H08 | Our own advice is that a person confirms every refund at first, until a week of results was compared by hand. | `evidence/week2/CLAIMS.md` | bdb4389 |

**What it does not do**

- Skips, pauses and swaps of subscriptions are not ready. They go to a person.
- Refunds for several items in one ticket are not ready.
- It has been tested only with simulated clients, never with a real company.
- One laptop runs everything. If it stops, requests wait or are lost. It is not a hosted system in a chosen region.
- Nothing checks the wording of the replies the built app sends.

## Rule check (`rule-check`, version 1)

- **What you get:** A short report that shows which of your written rules your refund or support desk breaks.
- **For whom:** Teams that already have a refund or support desk and changed its rules lately.
- **Price:** 120 USD, one report on one desk. One desk, one set of written rules, one report. The owner does the work by hand with the check tools.
- **Not for:** mobile app, data platform, website
- **How it is delivered:** a task for the owner; no software order. At most 3 at once.

| Claim | What we say | Evidence in this repository | Measured on |
|---|---|---|---|
| K01 | We planted 12 known bugs in one refund desk and our checks caught all 12. | `evidence/week2/checks/mutation-report.json` | bdb4389 |
| K02 | In a second desk the checks caught only 10 of 14 planted bugs, so a clean report is not proof that a desk has no bugs. | `evidence/week2/CLAIMS.md` | bdb4389 |

**What it does not do**

- It tests rules that are written down. It cannot find a rule that nobody wrote.
- It does not repair the desk.
- It has been used only on desks we built ourselves.

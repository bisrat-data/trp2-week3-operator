# The operator agent

A small team of AI agents that sells two software services for one owner. It finds teams that fit, writes to them, answers, books calls and starts pilots. It stops when somebody says stop, asks the owner before a price or an order, and goes on after a power cut without doing anything twice.

Everything here is **simulated**: the 35 teams, their emails, the owner's answers and the pilots. No email leaves this computer.

## Start it

You need Python 3.11 or newer and, for the real models, the Claude Code program (signed in).

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python -m pytest -q                                  # checks, no AI, several minutes
python -m market.week try-1                          # the sales week with a pretend model, free, about 20 seconds
```

The real sales week. First fill in and commit `predictions.yaml`.

```bash
OPERATOR_MODEL=claude-cli python -m market.week week-1
python -m market.export week-1                       # makes memory/, traces/ and evidence/sales-week/
python -m scripts.make_docs                          # writes the numbers into the documents
```

If it stops (Ctrl-C, no internet, model limit), run the same first command again. It goes on where it was.

The evals: `OPERATOR_MODEL=claude-cli python -m evals.run --k 3`. The door test: `python -m simhours.local`. A client run on this computer: `python -m simhours.rehearse`. Sim Hours: `OPERATOR_MODEL=claude-cli python -m simhours.relay` with the key in `SIMHOURS_OPERATOR_RELAY_KEY`.

## What is where

| Folder or file | What |
|---|---|
| `registry/` | The owner, the products, the agents and the templates, as data with schemas |
| `operator_agent/` | The shared loop (`engine.py`), rules (`policy.py`), safe sending (`outward.py`), context, memory |
| `market/` | 35 simulated teams, the owner's script, the four-week run |
| `simhours/` | The door for the Sim Hours market week (operator contract v1). `client.py` turns a client's own pages into registry entries, `client_engine.py` adds the CRM steps, `rehearse.py` plays a whole run on this computer |
| `evals/` | The exam: cases, runner, results |
| `memory/`, `traces/` | What the system remembered each week, and every step it took |
| `evidence/` | Week 2 files behind our product claims, the files of the sales week and of three practice weeks, and the Sim Hours scores |

Read next: [ARCHITECTURE](ARCHITECTURE.md), [CONTEXT](CONTEXT.md), [RESULTS](RESULTS.md), [FAILURES](FAILURES.md), [AUTONOMY](AUTONOMY.md), [CLAIMS](CLAIMS.md), [OFFER](OFFER.md), [RULES](RULES.md).

## Framework, models and credit

- **LangGraph** (with its SQLite checkpointer) saves each step, pauses for the owner and goes on after a crash. Also PyYAML, jsonschema, the MCP Python SDK and httpx2.
- **Models:** Claude Haiku for small jobs, Claude Sonnet for planning and conversation. `operator_agent/models.py` can also use any service with the OpenAI chat shape.
- **Reused from my Week 2 repository** (`trp2-week2-harness`): `simhours/backoff.py` is copied, `simhours/relay.py` and the Claude call in `models.py` are adapted.
- **Idea from a classmate:** testing the agent through the Sim Hours contract with every letter twice and power cuts (`simhours/local.py`). The code is our own.
- **Built this week with Claude Code as the coding tool:** everything else. The owner's decisions, such as the 450 USD pilot price, are mine. What I have confirmed and what is still a first setting is marked in [RULES](RULES.md).

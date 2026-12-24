#!/bin/sh
# The AI tests of the night: the team of agents, then one big agent, the same cases. The results go to GitHub on their own branch.
# sh scripts/night.sh
py=.venv/bin/python; [ -x "$py" ] || py=python3
export OPERATOR_MODEL="${OPERATOR_MODEL:-claude-cli}"
"$py" -c "from operator_agent import models; models.hello()" || { echo "The AI does not answer. Nothing was started."; exit 1; }
"$py" -m evals.run --system v2 --kind model --k 3
"$py" -m evals.run --system solo --kind model --k 3
git switch -q -C run-night-evals
"$py" -m scripts.make_docs
git add -A
if ! sh scripts/key-check.sh; then git reset -q; git switch -q main; exit 1; fi
git commit -q --allow-empty -m "AI tests of the night"
git push -q -f origin run-night-evals && echo "KEY CHECK OK. The results are on GitHub, branch run-night-evals."
git switch -q main

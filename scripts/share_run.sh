#!/bin/sh
# Makes the files of a run and puts them on their own branch on GitHub, after a key check. main is not changed.
# sh scripts/share_run.sh practice-1
set -e
run="$1"
[ -f "work/$run/run.json" ] || { echo "There is no run named '$run' in work/."; exit 1; }
py=.venv/bin/python; [ -x "$py" ] || py=python3
git switch -q -C "run-$run"
"$py" -m market.export "$run"
"$py" -m scripts.make_docs
git add -A
if ! sh scripts/key-check.sh; then git reset -q --hard; git switch -q main; exit 1; fi
git commit -q --allow-empty -m "Files of the run $run"
git push -q -f origin "run-$run"
git switch -q main
echo "KEY CHECK OK. Files of $run are on GitHub, branch run-$run."

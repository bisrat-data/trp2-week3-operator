#!/bin/sh
# Key check before each commit: stops when something that looks like a key is in the files to commit.
if git diff --cached -U0 | grep -E '^\+' | grep -nE 'sk-[A-Za-z0-9_-]{16,}|swrelay\.v1\.[A-Za-z0-9]|whsec_[A-Za-z0-9]{8,}|-----BEGIN [A-Z ]*PRIVATE|gh[pousr]_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}'; then
  echo "STOP: this looks like a key. Nothing was committed."; exit 1; fi

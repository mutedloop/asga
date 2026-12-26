#!/usr/bin/env bash
# Run from a fresh consumer workspace with ASGA checked out separately.
set -euo pipefail
engine="${1:?provide the ASGA checkout path}"
test ! -e .git
git init --quiet
echo '{"policy_version":1,"governed_docs":["CONSUMER.md"]}' > consumer.json
echo '# Consumer' > CONSUMER.md
echo 'raise RuntimeError("consumer module shadowed ASGA")' > asga.py

python3 -m venv .venv
.venv/bin/python -m pip install --no-deps --no-index "$engine"/dist/*.whl
cli=(.venv/bin/asga status --policy consumer.json --markdown)
"${cli[@]}"
rm CONSUMER.md
code=0
"${cli[@]}" > failure.log || code=$?
test "$code" = 1
grep -F 'missing governed document: CONSUMER.md' failure.log
echo '# Consumer' > CONSUMER.md

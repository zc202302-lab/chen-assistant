#!/usr/bin/env bash
# Exercise production packaging from a disposable Git checkout, never the host deployment.
set -euo pipefail
sandbox="$(mktemp -d)"
trap 'git worktree remove --force "$sandbox/site"; rmdir "$sandbox"' EXIT
git worktree add --quiet --detach "$sandbox/site" HEAD
cd "$sandbox/site"
python -m venv --system-site-packages .venv
export PYTHONPATH="$PWD" APP_DB_PATH="$sandbox/component-test.db"
bash scripts/release_components.sh
.venv/bin/python tests/component_release_contract.py
base=.venv/chen-components
old="$(readlink "$base/payments")"
media="$(readlink "$base/images")"
# Simulate a previous version only in this temporary checkout.
echo previous > "$old/.digest"
bash scripts/release_components.sh
new="$(readlink "$base/payments")"
[[ "$old" != "$new" && "$media" == "$(readlink "$base/images")" ]]
bash scripts/release_components.sh rollback payments
[[ "$old" == "$(readlink "$base/payments")" ]]
bash scripts/release_components.sh rollback payments
[[ "$new" == "$(readlink "$base/payments")" ]]
.venv/bin/python tests/component_release_contract.py

#!/usr/bin/env bash
# Gate any release of a renderer on its own dependency audit. A core-only
# revision retains the already-installed renderer, audited on its own schedule.
set -euo pipefail
case "$1" in images|recipes) ;; *) exit 2;; esac
base=""
if [[ "${GITHUB_EVENT_NAME:-}" == pull_request ]]; then
  base="$(git merge-base "origin/$GITHUB_BASE_REF" HEAD)"
elif [[ "${GITHUB_EVENT_NAME:-}" == push ]]; then
  base="$(git rev-parse HEAD^1)"
fi
if [[ -n "$base" ]] && git diff --quiet "$base" HEAD -- "app/components/$1" app/component_runtime.py app/fonts app/business_processes.py app/recipe_print_pdf.py scripts/release_components.sh scripts/audit_component.sh deploy.sh .github/workflows/rebuild-check.yml; then
  echo "No $1 package change; independent dependency audit remains active."
else
  pip-audit -r "app/components/$1/requirements.txt"
fi

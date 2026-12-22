#!/usr/bin/env bash
# Run after fast-forwarding to an approved main revision. Keep old releases for rollback.
set -euo pipefail
cd "$(dirname "$0")/.."
base="$PWD/.venv/chen-components"
mkdir -p "$base/releases"
publish() {
  local name="$1" target="$2"
  ln -s "$target" "$base/.$name-$$"
  mv -Tf "$base/.$name-$$" "$base/$name"
}
if [[ "${1:-}" == rollback ]]; then
  [[ "$2" =~ ^(payments|customers|images|recipes)$ && -L "$base/$2.previous" ]]
  old="$(readlink "$base/$2.previous")"
  [[ -d "$old" ]]
  publish "$2.previous" "$(readlink "$base/$2")"
  publish "$2" "$old"
  exit 0
fi
declare -A ready
for name in customers payments images recipes; do
  src="app/components/$name"
  digest="$(git rev-parse "HEAD:$src")"
  if [[ "$name" == recipes ]]; then digest="$digest-$(git rev-parse HEAD:app/fonts/ChenRecipeSans.ttf.z)"; fi
  if [[ -f "$base/$name/.digest" && "$(cat "$base/$name/.digest")" == "$digest" ]]; then continue; fi
  target="$(mktemp -d "$base/releases/$name.XXXXXXXX")"
  chmod 755 "$target"
  cp "$src"/*.py "$target/"
  if [[ -f "$src/requirements.txt" ]]; then
    cp "$src/requirements.txt" "$target/"
    if [[ "$name" == recipes ]]; then
      mkdir "$target/fonts"
      cp app/fonts/ChenRecipeSans.ttf.z "$target/fonts/"
    fi
    .venv/bin/python -m venv "$target/env"
    "$target/env/bin/python" -m pip install -q -r "$target/requirements.txt"
    "$target/env/bin/python" -m pip check
    "$target/env/bin/python" -I "$target/worker.py" --check
  else
    .venv/bin/python - "$target" <<'PY'
from pathlib import Path
import sys
from app.component_runtime import _load
_load(Path(sys.argv[1]) / 'policy.py')
PY
  fi
  echo "$digest" > "$target/.digest"
  ready[$name]="$target"
done
for name in "${!ready[@]}"; do
  if [[ -L "$base/$name" ]]; then publish "$name.previous" "$(readlink "$base/$name")"; fi
  publish "$name" "${ready[$name]}"
  echo "Activated $name"
done

#!/usr/bin/env bash
# The installed legacy timer detects deploy.sh, but does not detect quality-only
# updates. Its first upgrade can install this module without restarting the site.
quality_only_changes() {
  local list="$1" path has_quality=0
  [[ -s "$list" ]] || return 1
  while IFS= read -r path; do
    [[ -z "$path" ]] && continue
    case "$path" in
      quality_inspection/*) has_quality=1 ;;
      docs/*|deploy.sh|scripts/auto_deploy_main.sh) ;;
      *) return 1 ;;
    esac
  done < "$list"
  [[ "$has_quality" -eq 1 ]]
}

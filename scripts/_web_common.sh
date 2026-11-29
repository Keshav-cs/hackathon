# Sourced by deploy/build_web.sh and scripts/run_web_local.sh.
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
set -a; . "$ROOT/deploy/web.env"; set +a

# A test branch that is missing commits from main is how the demo login drifted (priya.sharma vs rahul.sharma).
warn_if_behind_main() {
  git -C "$ROOT" fetch -q origin main 2>/dev/null || return 0
  local behind
  behind="$(git -C "$ROOT" rev-list --count HEAD..origin/main 2>/dev/null || echo 0)"
  if [[ "$behind" != "0" ]]; then
    echo "WARNING: this branch is $behind commit(s) behind origin/main. Merge main before comparing with prod." >&2
    git -C "$ROOT" log --oneline HEAD..origin/main | head -5 >&2
  fi
}

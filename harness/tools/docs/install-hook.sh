#!/bin/sh
# Installs the wiki sync into the Unity project's pre-push hook, chained AFTER the existing hook (git-lfs).
# Git has no post-push hook: the existing hook still decides the push; the sync is started detached
# afterwards and can never block, slow, or fail it. Idempotent. `--uninstall` restores the original.
#   tools/unity-harness/docs/install-hook.sh [--uninstall] [repo]   (repo default: unityProject in unity-harness.json)
set -eu
here=$(cd "$(dirname "$0")" && pwd -P)
uninstall=0
[ "${1:-}" = "--uninstall" ] && { uninstall=1; shift; }
root=$(cd "$here/../../.." && pwd -P)
proj=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("unityProject", "."))' "$root/unity-harness.json" 2>/dev/null || echo .)
repo=$(cd "${1:-$root/$proj}" && pwd -P)
hooks=$(cd "$repo" && cd "$(git rev-parse --git-path hooks)" && pwd -P)  # honours core.hooksPath
hook="$hooks/pre-push"
chained="$hooks/pre-push.chained"
marker="# docs-pipeline hook"

if [ $uninstall = 1 ]; then
  grep -q "$marker" "$hook" 2>/dev/null || { echo "not installed"; exit 0; }
  if [ -f "$chained" ]; then mv "$chained" "$hook"; else rm "$hook"; fi
  echo "uninstalled; $hook restored"
  exit 0
fi

if grep -q "$marker" "$hook" 2>/dev/null; then echo "already installed in $hook"; exit 0; fi
[ -f "$hook" ] && mv "$hook" "$chained"

cat > "$hook" <<EOF
#!/bin/sh
$marker (installed by $here/install-hook.sh; original hook kept as pre-push.chained)
# 1. The chained hook (git-lfs pre-push) runs first with the same args and stdin; its exit code decides the push.
hooks=\$(dirname "\$0")
refs=\$(cat)
if [ -x "\$hooks/pre-push.chained" ]; then
  printf '%s' "\${refs:+\$refs
}" | "\$hooks/pre-push.chained" "\$@" || exit \$?
fi
# 2. Wiki sync, detached: never blocks, slows, or fails the push. Log: <git-dir>/docs-pipeline.log (untracked).
#    DOCS_SYNC_ARGS passes flags through (e.g. --dry-run); DOCS_SYNC=0 skips. A push of only the sync's own
#    branch (wiki-sync) skips too: it has no new source, and syncing on it re-ran the model on every push.
if [ "\${DOCS_SYNC:-1}" != 0 ] && printf '%s' "\$refs" | grep -qv '^refs/heads/wiki-sync '; then
  log="\$(git rev-parse --absolute-git-dir 2>/dev/null)/docs-pipeline.log"
  ( PATH="\$HOME/.local/bin:/opt/homebrew/bin:\$PATH" nohup uv run --quiet --script "$here/wiki.py" sync \${DOCS_SYNC_ARGS:-} \\
      >>"\$log" 2>&1 </dev/null & ) >/dev/null 2>&1 || true
fi
exit 0
EOF
chmod +x "$hook"
echo "installed: $hook (chains $( [ -f "$chained" ] && echo pre-push.chained || echo nothing ))"

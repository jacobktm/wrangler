#!/usr/bin/env bash
# Install this repository's git hooks.  Run it after every clone: git does not carry hooks between machines, and an
# uninstalled hook is a rule nobody enforces.
#
#   scripts/install-git-hooks.sh
set -u
cd "$(dirname "$0")/.."

if [[ ! -d .git ]]; then
  echo "no .git here: this must run inside the repository's own checkout (not a worktree's .git file directory)"
  exit 2
fi

hook=".git/hooks/pre-commit"
if [[ -e "$hook" && ! -e "$hook.wrangler-backup" ]]; then
  # A replaced hook is a silently lost rule, so the old one is kept rather than overwritten.
  mv "$hook" "$hook.wrangler-backup"
  echo "moved the existing hook to $hook.wrangler-backup"
fi

cat > "$hook" <<'HOOK'
#!/usr/bin/env bash
# The rules that must not depend on anyone remembering: a secret, a digest of a secret, a network's name, or a forced
# radio scan must never enter this repository's history.  Written 2026-12-30, the day the same mistake appeared three
# times in three costumes - a docstring quoting the passphrase "to warn about it", a sha256 prefix of it in a docs
# table, and a denylist of the forbidden strings inside the script meant to catch them.
#
# It reads the **staged** bytes, so it judges the commit rather than the working tree, and it asks the hub for the
# values that are actually configured rather than keeping a list of them here.
set -u
PY=$(command -v python3 || true)
[[ -n "$PY" ]] || { echo "pre-commit: no python3, refusing to guess that the content is clean"; exit 1; }

fail=0
for check in scripts/check_staged_secrets.py scripts/check_network_names.py; do
  if [[ -f "$check" ]]; then
    "$PY" "$check" || fail=1
  else
    echo "pre-commit: $check is missing - the gate itself is part of the rule"
    fail=1
  fi
done
if [[ $fail -ne 0 ]]; then
  cat <<'MSG'

pre-commit: refused.
A key, a digest of a key, and a network's name live in the hub's settings page and nowhere else.  If a finding is a
deliberate exception - a build id, a checklist revision, a fixture that must hold a credential-shaped string - put
`hygiene: allow` on that line and say why in the sentence above it.
MSG
  exit 1
fi
exit 0
HOOK

chmod +x "$hook"
echo "installed $hook"
echo "checks it runs: scripts/check_staged_secrets.py (staged bytes, hub values fetched live), scripts/check_network_names.py"
echo "not installed as a hook, still run by hand and by the local gate: check_names.py check_attrs.py check_imports.py"
echo "  check_calls.py check_upstream.py check_probe_protocol.py check_checklist_friendly.py"

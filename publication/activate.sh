#!/bin/sh
# One-time setup on the maintainer's own computer. Never run this on a public runner.
set -eu
umask 077
repo=opentanuki/api
keydir="${XDG_CONFIG_HOME:-$HOME/.config}/opentanuki"
key="$keydir/ot-v1-a.pem"
test -z "${GITHUB_ACTIONS:-}" || { echo 'Run locally, outside Actions.' >&2; exit 1; }
gh auth status --hostname github.com >/dev/null
existing=$(gh secret list --repo "$repo" --json name --jq '.[].name')
if printf '%s\n' "$existing" | grep -qx OT_V1_SIGNING_KEY; then
    echo 'OT_V1_SIGNING_KEY already exists. Never overwrite it. Use the update workflow.' >&2
    exit 1
fi
tags=$(gh api --paginate "repos/$repo/releases?per_page=100" --jq '.[].tag_name')
if printf '%s\n' "$tags" | grep -qx v1-publication-state; then
    echo 'Existing publication. Restore the original key and run update instead.' >&2
    exit 1
fi
mkdir -p "$keydir"
if git -C "$keydir" rev-parse --git-dir >/dev/null 2>&1; then
    echo 'Refusing to write a secret inside a Git repository.' >&2
    exit 1
fi
if test -e "$key" || test -L "$key"; then
    echo "Existing $key. Preserve it and follow the recovery instructions." >&2
    exit 1
fi
(set -C; openssl genpkey -algorithm ED25519 > "$key")
openssl pkey -in "$key" -check -noout
echo "Keep a secure backup of $key. Never share it."
echo 'Public key for the client (ot-v1-a)'
openssl pkey -in "$key" -pubout -outform DER | tail -c 32 | openssl base64 -A
printf '\n'
gh secret set OT_V1_SIGNING_KEY --repo "$repo" < "$key"
gh workflow run pages.yml --repo "$repo" --ref main -f mode=bootstrap -f limit=1
echo 'Follow https://github.com/opentanuki/api/actions/workflows/pages.yml'

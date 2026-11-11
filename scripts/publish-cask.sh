#!/bin/sh
# Copy a release's Homebrew cask into the tap, so `brew install --cask realjru/tap/task-trace` gets it.
# Uses your local `gh` login; nothing is stored in GitHub Actions.
#
#   sh scripts/publish-cask.sh v0.7.0
set -eu
TAG="${1:?usage: sh scripts/publish-cask.sh <release tag>}"
REPO="${TASK_TRACE_REPO:-realjru/task-trace}"
TAP="${TASK_TRACE_TAP:-realjru/homebrew-tap}"

WORK=$(mktemp -d "${TMPDIR:-/tmp}/tasktrace-tap.XXXXXX")
trap 'rm -rf "$WORK"' EXIT

gh release download "$TAG" --repo "$REPO" --pattern task-trace.rb --dir "$WORK"
grep -q "releases/download/$TAG/" "$WORK/task-trace.rb" || { echo "The cask in $TAG does not point at $TAG's files." >&2; exit 1; }
ruby -c "$WORK/task-trace.rb" >/dev/null

gh repo clone "$TAP" "$WORK/tap" -- --quiet
mkdir -p "$WORK/tap/Casks"
cp "$WORK/task-trace.rb" "$WORK/tap/Casks/task-trace.rb"
cd "$WORK/tap"
if git diff --quiet -- Casks/task-trace.rb && git ls-files --error-unmatch Casks/task-trace.rb >/dev/null 2>&1; then
  echo "The tap already has the cask from $TAG."
  exit 0
fi
git add Casks/task-trace.rb
# Commit as the GitHub account's private noreply address, not this machine's name.
LOGIN=$(gh api user --jq .login); ID=$(gh api user --jq .id)
git -c user.name="$LOGIN" -c user.email="$ID+$LOGIN@users.noreply.github.com" commit --quiet -m "task-trace $TAG"
git push --quiet
echo "Published the cask from $TAG to $TAP."

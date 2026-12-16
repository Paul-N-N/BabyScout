#!/bin/bash
# Usage: scripts/check-commits.sh <git-range>   e.g. origin/main..HEAD
set -u
range=${1:?usage: check-commits.sh <git-range>}
fail=0
while IFS= read -r subject; do
  [ -z "$subject" ] && continue
  if ! printf '%s' "$subject" | grep -Eq '^(feat|fix|docs|style|refactor|perf|test|build|ci|chore|revert)(\([a-z0-9._/-]+\))?!?: .+'; then
    echo "NON-CONVENTIONAL: $subject"
    fail=1
  fi
done < <(git log --no-merges --format=%s "$range")
exit $fail

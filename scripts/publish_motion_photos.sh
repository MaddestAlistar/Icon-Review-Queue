#!/usr/bin/env bash
# Publish only a conversion computed from the current queue. Review decisions
# live in the same JSON, so even a clean textual merge could be wrong.
set -euo pipefail

repo=$(git rev-parse --show-toplevel)
git fetch --quiet --no-tags origin refs/heads/main
snapshot=$(git rev-parse FETCH_HEAD)
work=$(mktemp -d)
git worktree add --quiet --detach "$work" "$snapshot"
trap 'git -C "$repo" worktree remove --force "$work"' EXIT
cd "$work"

for attempt in 1 2 3 4 5; do
  # Keep the previous commit for transient push errors. If main changed,
  # discard that attempt and let the converter re-check every status.
  if [[ $(git rev-parse HEAD) == "$snapshot" ]]; then
    python3 scripts/convert_motion_photos.py
    if [[ -d pending ]]; then git add -- pending/; fi
    if git diff --cached --quiet; then
      echo "No pending conversions"
      exit 0
    fi
    git -c user.name='github-actions[bot]' \
        -c user.email='41898282+github-actions[bot]@users.noreply.github.com' \
        commit -qm "queue: generate review-ready Motion Photo GIFs"
  fi

  if git push origin HEAD:refs/heads/main; then exit 0; fi
  git fetch --quiet --no-tags origin refs/heads/main
  latest=$(git rev-parse FETCH_HEAD)
  if git merge-base --is-ancestor HEAD "$latest"; then exit 0; fi
  if [[ "$latest" != "$snapshot" ]]; then
    echo "Queue changed during attempt $attempt. Rechecking the latest submissions."
    snapshot=$latest
    git switch --quiet --detach "$snapshot"
  elif [[ "$attempt" -lt 5 ]]; then
    sleep "$attempt"
  fi
done

echo "::error::Unable to publish after five attempts. The queue needs another run."
exit 1

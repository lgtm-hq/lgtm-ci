#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Propose only verified stale CVEs from the scanned default-branch revision.
set -euo pipefail

scripts=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
: "${GH_TOKEN:?Missing cleanup App token}"
# gh diagnostics can quote arbitrary repository text. Replay both streams
# through the same command guard as the OSV cleanup, including on failure.
# shellcheck source=../lib/annotation.sh
source "$scripts/lib/annotation.sh"
log=$(mktemp)
trap 'github_replay_untrusted trivyignore <"$log" 2>&3; rm -f "$log"' EXIT
exec 3>&2 >"$log" 2>&1

repo=${GITHUB_REPOSITORY:?}
base=$("$scripts/lib/github/run-gh" api "repos/$repo" --jq .default_branch)
if [[ -z "$base" || "${GITHUB_REF:?}" != "refs/heads/$base" ]]; then
	echo "Refusing cleanup outside the current default branch" >&2
	exit 1
fi
case "${GITHUB_EVENT_NAME:?}" in
schedule | push | workflow_dispatch) ;;
*) exit 1 ;;
esac
head=$("$scripts/lib/github/run-gh" api "repos/$repo/branches/$base" --jq .commit.sha)
if [[ "$head" != "${GITHUB_SHA:?}" ]]; then
	echo "The default branch changed after scanning. Rerun the audit." >&2
	exit 1
fi

# Serialize writers in the workflow. Never update an existing review in place.
open=$("$scripts/lib/github/run-gh" pr list --repo "$repo" --base "$base" --state open \
	--search "head:chore/remove-stale-trivy-" --json headRefName,isCrossRepository \
	--jq '.[] | select(.isCrossRepository == false) | .headRefName | select(startswith("chore/remove-stale-trivy-"))')
if [[ -n "$open" ]]; then
	echo "A Trivy cleanup PR is already open."
	exit 0
fi

python3 -I "$scripts/security/trivyignore.py" prune
branch="chore/remove-stale-trivy-${GITHUB_RUN_ID:?}-${GITHUB_RUN_ATTEMPT:?}-$RANDOM"
title="chore(security): remove stale Trivy suppressions"
body="No scanned image reported these CVEs at $head. Review the image coverage before merging.

${STALE_IDS:?}

[Audit run](${GITHUB_SERVER_URL:?}/$repo/actions/runs/$GITHUB_RUN_ID)"
bash "$scripts/git/create-signed-commit.sh" --repository "$repo" --branch "$branch" \
	--mode reset --base "$head" --message "$title" --file "${CONFIG_PATH:?}"
if ! "$scripts/lib/github/run-gh" pr create --repo "$repo" --base "$base" --head "$branch" --title "$title" --body "$body"; then
	# A lost response can mean a PR exists. Do not delete its branch.
	echo "Check the cleanup branch $branch for a PR before retrying." >&2
	exit 1
fi

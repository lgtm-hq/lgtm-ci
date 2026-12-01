#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Resolve the labels an automatic issue asks for against the labels
#          the repository has. Shared by report-release-failure.sh and
#          report-pending-approval.sh (#1763).
#
# Usage:
#   source "$SCRIPT_DIR/../lib/github/issue_labels.sh"
#   local -a label_args
#   issue_label_args label_args "bug,ci,release"
#   gh issue create ... "${label_args[@]}"
#
# Needs GITHUB_REPOSITORY and a gh that can read the repository's labels.

[[ -n "${_LGTM_CI_GITHUB_ISSUE_LABELS_LOADED:-}" ]] && return 0
readonly _LGTM_CI_GITHUB_ISSUE_LABELS_LOADED=1

# shellcheck source=../log.sh
source "$(dirname "${BASH_SOURCE[0]}")/../log.sh"

# issue_label_args <array name> <comma-separated labels>
# Fill the named array with `--label <name>` pairs for each wanted label the
# repository has. One listing (`gh label` has no `view` subcommand, so a
# per-label probe never matched and every issue was filed unlabelled) and a
# case-insensitive match, because GitHub label names are; the argument passed
# on is the repository's own spelling. Labels the repository lacks are
# skipped with a log line, never created. A failed listing files without
# labels: a label is never worth a lost issue.
issue_label_args() {
	local -n _label_args=$1
	local wanted_labels="$2"
	local label existing wanted canonical applied
	local repo="${GITHUB_REPOSITORY:?GITHUB_REPOSITORY is required}"

	_label_args=()
	if ! existing="$(gh label list --repo "$repo" --json name --limit 500 --jq '.[].name' 2>/dev/null)"; then
		log_info "Could not list issue labels for ${repo}; filing without labels"
		return 0
	fi
	local -a labels
	local -a applied_names=()
	IFS=',' read -ra labels <<<"$wanted_labels"
	for label in "${labels[@]}"; do
		label="$(printf '%s\n' "$label" | sed 's/^[[:space:]]*//;s/[[:space:]]*$//')"
		if [[ -z "$label" ]]; then
			continue
		fi
		wanted="$(printf '%s' "$label" | tr '[:upper:]' '[:lower:]')"
		canonical="$(printf '%s\n' "$existing" | awk -v wanted="$wanted" 'tolower($0) == wanted { print; exit }')"
		if [[ -n "$canonical" ]]; then
			_label_args+=(--label "$canonical")
			applied_names+=("$canonical")
		else
			log_info "Skipping missing issue label '$label'"
		fi
	done
	if ((${#applied_names[@]} > 0)); then
		applied="$(printf '%s, ' "${applied_names[@]}")"
		log_info "Applying issue labels: ${applied%, }"
	fi
}

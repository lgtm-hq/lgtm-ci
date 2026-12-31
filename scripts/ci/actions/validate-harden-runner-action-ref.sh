#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Ensure reusables invoke step-security/harden-runner directly (#412/#420)
#
# Usage:
#   bash scripts/ci/actions/validate-harden-runner-action-ref.sh

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../../.." && pwd)"
# Overridable so tests can point the validator at a fixture directory. The
# release-specific checks below tolerate missing files, so a fixture
# dir containing only reusable-*.yml is safe.
WORKFLOWS_DIR="${WORKFLOWS_DIR:-$REPO_ROOT/.github/workflows}"

HARDEN_SHA='2729a7c62761011636927c1fdd6ae297c79cf96c' # v2.24.1
# Tag is parsed from the HARDEN_SHA comment so Renovate's one-line bump
# stays the error-message SSoT (do not hardcode vX.Y.Z here).
HARDEN_TAG="$(sed -nE "s/^HARDEN_SHA='[a-f0-9]{40}' # (v[0-9.]+).*/\1/p" "${BASH_SOURCE[0]}")"
if [[ -z "$HARDEN_TAG" ]]; then
	echo "validate-harden-runner-action-ref: failed to parse version comment on HARDEN_SHA" >&2
	exit 1
fi
STEP_SECURITY_HARDEN_RE="^[[:space:]]+uses:[[:space:]]+step-security/harden-runner@${HARDEN_SHA}([[:space:]]+#.*)?[[:space:]]*$"
# resolve-egress-allowlist and the bundled harden-runner composite were
# removed in #913; any reference is a stale pattern that cannot enforce.
TOOLING_RESOLVE_RE='^[[:space:]]+uses:[[:space:]]+\./\.lgtm-ci-tooling/\.github/actions/resolve-egress-allowlist[[:space:]]*$'
TOOLING_HARDEN_RE='^[[:space:]]+uses:[[:space:]]+\./\.lgtm-ci-tooling/\.github/actions/harden-runner[[:space:]]*$'
IN_REPO_RESOLVE_RE='^[[:space:]]+uses:[[:space:]]+\./\.github/actions/resolve-egress-allowlist[[:space:]]*$'
IN_REPO_HARDEN_RE='^[[:space:]]+uses:[[:space:]]+\./\.github/actions/harden-runner[[:space:]]*$'
REMOTE_EGRESS_RE='lgtm-hq/lgtm-ci/\.github/actions/(harden-runner|resolve-egress-allowlist)@'
TOOLING_CAH_RE='^[[:space:]]+uses:[[:space:]]+\./\.lgtm-ci-tooling/\.github/actions/checkout-and-harden[[:space:]]*$'
ANY_STEP_SECURITY_HARDEN_RE='^[[:space:]]+uses:[[:space:]]+step-security/harden-runner@'
# The one block allowed to read needs.*: the scorecard job cannot carry the
# preset map (the Scorecard API rejects workflow and job env, #1173), so it
# takes the allowlist its egress-preset job composed. needs outputs are fixed
# before the job starts, so the pre hook sees them.
# shellcheck disable=SC2016 # literal expression text, not a shell expansion
SCORECARD_NEEDS_AE='allowed-endpoints: ${{ needs.egress-preset.outputs.allowed-endpoints }}'

violations=0

discover_reusable_workflows() {
	find "$WORKFLOWS_DIR" -name 'reusable-*.yml' -print0
}

_check_job_egress_order() {
	local workflow="$1"
	local wf_name="${workflow##*/}"

	while IFS= read -r msg; do
		[[ -z "$msg" ]] && continue
		echo "$msg" >&2
		violations=$((violations + 1))
	done < <(
		awk -v wf="$wf_name" '
			function report(msg) {
				print wf ": " msg
			}
			BEGIN {
				in_jobs = 0
				tooling_line = 0
				resolve_line = 0
				cah_line = 0
				job_indent = -1
			}
			/^jobs:/ {
				in_jobs = 1
				next
			}
			!in_jobs {
				next
			}
			# Job-key boundary at the actual job indent, detected from the
			# first key under jobs:. This resets carried state for 2-space,
			# 4-space, or quoted job keys alike, so a deeper-indented job
			# cannot inherit a prior job tooling checkout and bypass the
			# contract (\047 = single quote).
			{
				if ($0 ~ /^ +(["\047][^"\047]*["\047]|[a-zA-Z_][a-zA-Z0-9_-]*): *$/) {
					lead = $0
					sub(/[^ ].*$/, "", lead)
					if (job_indent < 0) {
						job_indent = length(lead)
					}
					if (length(lead) == job_indent) {
						tooling_line = 0
						resolve_line = 0
						cah_line = 0
						next
					}
				}
			}
			$0 ~ /^[[:space:]]+- name: Checkout lgtm-ci bootstrap tooling/ {
				tooling_line = NR
				next
			}
			$0 ~ /^[[:space:]]+- name: Checkout lgtm-ci tooling/ {
				if (resolve_line == 0 && cah_line == 0) {
					tooling_line = NR
				}
				next
			}
			$0 ~ /^[[:space:]]+uses:[[:space:]]+\.\/\.lgtm-ci-tooling\/\.github\/actions\/checkout-and-harden/ {
				if (tooling_line == 0 || tooling_line >= NR) {
					report("Checkout lgtm-ci tooling must precede checkout-and-harden (checkout-and-harden at line " NR ")")
				}
				cah_line = NR
				next
			}
			$0 ~ /^[[:space:]]+uses:[[:space:]]+step-security\/harden-runner@/ {
				# Harden may be first (required) while tooling/cah come later for
				# scripts-dir resolution; do not require cah/resolve before harden.
				resolve_line = 0
				cah_line = 0
				next
			}
		' "$workflow"
	)
}

_check_harden_with_blocks() {
	local workflow="$1"
	local wf_name="${workflow##*/}"
	local line_num
	local block
	local next_step_re='^[[:space:]]{6}- (name|uses|run):'

	# The waived scorecard block (SCORECARD_NEEDS_AE) hardens with whatever
	# the egress-preset job outputs. Its publication step writes that output
	# (#2173), so the list the step takes in gets the same analysis,
	# and the waiver only applies while the scorecard job needs that job.
	local scorecard_waiver=0
	if [[ "$wf_name" == "reusable-scorecards.yml" ]]; then
		local out_block
		out_block="$(awk '
			/^  egress-preset:$/ { in_job = 1; next }
			in_job && /^  [A-Za-z0-9_-]+:$/ { in_job = 0 }
			in_job && /^      allowed-endpoints: \$\{\{ steps\.scorecard-publication\.outputs\.allowed-endpoints \}\}$/ { wired = 1 }
			in_job && wired && sub(/^          ALLOWED_ENDPOINTS:/, "          allowed-endpoints:") { on = 1; print; next }
			on && /^            / { print; next } { on = 0 }
		' "$workflow")"
		if [[ -z "$out_block" ]]; then
			echo "${wf_name}: egress-preset job must output allowed-endpoints for the scorecard job" >&2
			violations=$((violations + 1))
		else
			while IFS= read -r msg; do
				[[ -z "$msg" ]] && continue
				echo "${wf_name}: egress-preset outputs.allowed-endpoints: ${msg}" >&2
				violations=$((violations + 1))
			done < <(_allowed_endpoints_violations <<<"$out_block")
		fi
		if awk '
			/^  scorecards:$/ { in_job = 1; next }
			in_job && /^  [A-Za-z0-9_-]+:$/ { in_job = 0 }
			in_job && /^    needs: egress-preset$/ { found = 1 }
			END { exit !found }
		' "$workflow"; then
			scorecard_waiver=1
		fi
	fi

	while IFS= read -r line_num; do
		[[ -z "$line_num" ]] && continue
		block="$(
			awk -v start="$line_num" -v stop_re="$next_step_re" '
				NR == start { print; next }
				NR > start {
					if ($0 ~ stop_re) {
						exit
					}
					print
				}
			' "$workflow"
		)"
		# harden-runner's pre hook runs at job start, before any step exists.
		# #913 contract: allowed-endpoints is an expression that selects a
		# preset from the workflow's literal env map (optionally combined with
		# inputs.*); never a hand-maintained host list, never step outputs.
		local ae_block
		ae_block="$(awk '/^[[:space:]]+allowed-endpoints:/ { on = 1 } on' <<<"$block")"
		if [[ -z "$ae_block" ]]; then
			echo "${wf_name}:${line_num}: step-security/harden-runner must set allowed-endpoints" >&2
			violations=$((violations + 1))
			continue
		fi
		if ((scorecard_waiver)) && [[ "$(sed -e 's/^[[:space:]]*//' -e '/^#/d' -e '/^$/d' <<<"$ae_block")" == "$SCORECARD_NEEDS_AE" ]]; then
			continue
		fi
		while IFS= read -r msg; do
			[[ -z "$msg" ]] && continue
			echo "${wf_name}:${line_num}: ${msg}" >&2
			violations=$((violations + 1))
		done < <(_allowed_endpoints_violations <<<"$ae_block")
	done < <(grep -nE "$ANY_STEP_SECURITY_HARDEN_RE" "$workflow" | cut -d: -f1)
}

# Analyse one harden-runner allowed-endpoints value (stdin: the key line and
# its continuation lines). Prints one violation per line, nothing when clean.
# Comments are dropped; `${{ ... }}` spans are analysed as expressions (only the
# inputs and env contexts may appear, and one span must select from the preset
# map); everything outside the spans must contain no host:port token.
_allowed_endpoints_violations() {
	local block
	block="$(cat)"
	AE_BLOCK="$block" python3 - <<'PY'
import os
import re

text = os.environ["AE_BLOCK"]
text = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))
spans = re.findall(r"\$\{\{(.*?)\}\}", text, flags=re.S)
if not any("fromJSON(env.LGTM_CI_EGRESS_PRESETS)" in span for span in spans):
    print(
        "step-security/harden-runner allowed-endpoints must select a preset via "
        "fromJSON(env.LGTM_CI_EGRESS_PRESETS) (#913); hand-maintained host lists drift"
    )
for span in spans:
    unquoted = re.sub(r"'[^']*'", "''", span)
    bad = sorted({ctx for ctx in re.findall(r"\b([A-Za-z_][A-Za-z0-9_]*)\.", unquoted) if ctx not in {"inputs", "env"}})
    if bad:
        print(
            "step-security/harden-runner allowed-endpoints may reference only inputs.* and env.* "
            f"(pre hook sees nothing computed in a step); found: {', '.join(bad)}"
        )
outside = re.sub(r"\$\{\{.*?\}\}", " ", text, flags=re.S)
outside = re.sub(r"^\s*allowed-endpoints:\s*[>|][-+]?\s*$", "", outside, flags=re.M)
outside = re.sub(r"^\s*allowed-endpoints:", "", outside, flags=re.M)
hosts = re.findall(r"(?<![\w.*-])[A-Za-z0-9*][A-Za-z0-9.*-]*:[0-9]+(?![\w.*-])", outside)
if hosts:
    print(
        "step-security/harden-runner allowed-endpoints contains a literal host:port "
        f"({', '.join(hosts)}); add it to a preset in scripts/ci/lib/egress/presets.sh instead"
    )
PY
}

_check_release_two_phase_sparse() {
	local workflow="$1"
	local wf_name="${workflow##*/}"

	[[ -f "$workflow" ]] || return 0
	grep -q 'Checkout lgtm-ci bootstrap tooling' "$workflow" || return 0

	while IFS= read -r msg; do
		[[ -z "$msg" ]] && continue
		echo "$msg" >&2
		violations=$((violations + 1))
	done < <(
		awk -v wf="$wf_name" '
			/Checkout lgtm-ci bootstrap tooling/ { saw_egress = 1 }
			saw_egress && /- name: Checkout lgtm-ci tooling/ { block = 1 }
			block && /^[[:space:]]+sparse-checkout: \|/ {
				in_sparse = 1
				has_scripts = 0
				has_stale = 0
				next
			}
			in_sparse && /scripts\/ci\// { has_scripts = 1 }
			in_sparse && /\.github\/actions\/(harden-runner|resolve-egress-allowlist)/ { has_stale = 1 }
			in_sparse && /^[[:space:]]+[a-zA-Z]/ && !/^[[:space:]]+\./ && !/^[[:space:]]+scripts/ {
				if (!has_scripts) {
					print wf ": multiline sparse-checkout after bootstrap tooling must include scripts/ci/"
				}
				if (has_stale) {
					print wf ": sparse-checkout lists a removed egress composite (harden-runner / resolve-egress-allowlist, #913)"
				}
				in_sparse = 0
				block = 0
			}
		' "$workflow"
	)
}

_check_checkout_and_harden() {
	local workflow="$1"
	local wf_name="${workflow##*/}"

	grep -qE "$TOOLING_CAH_RE" "$workflow" || return 0
	if ! grep -qE 'Checkout lgtm-ci (bootstrap )?tooling' "$workflow"; then
		echo "${wf_name}: missing bootstrap Checkout lgtm-ci tooling step before checkout-and-harden" >&2
		violations=$((violations + 1))
	fi
	if ! awk '
		BEGIN { in_jobs = 0; tooling = 0; job_indent = -1 }
		/^jobs:/ { in_jobs = 1; next }
		!in_jobs { next }
		# Job-key boundary: reset the tooling checkout carried from a
		# previous job. The boundary indent is detected from the first key
		# under jobs:, so bare or quoted job keys at any indentation
		# (2-space, 4-space, single- or double-quoted "release":) reset the
		# carried checkout and cannot bypass this contract (\047 = single quote).
		{
			if ($0 ~ /^ +(["\047][^"\047]*["\047]|[a-zA-Z_][a-zA-Z0-9_-]*): *$/) {
				lead = $0
				sub(/[^ ].*$/, "", lead)
				if (job_indent < 0) { job_indent = length(lead) }
				if (length(lead) == job_indent) { tooling = 0; next }
			}
		}
		/- name: Checkout lgtm-ci (bootstrap )?tooling/ { tooling = NR }
		/uses:[[:space:]]+\.\/\.lgtm-ci-tooling\/\.github\/actions\/checkout-and-harden/ {
			if (tooling == 0 || tooling >= NR) {
				bad = 1
			}
			tooling = 0
		}
		END { exit bad }
	' "$workflow"; then
		echo "${wf_name}: Checkout lgtm-ci tooling must precede checkout-and-harden" >&2
		violations=$((violations + 1))
	fi
	if grep -qE "$IN_REPO_RESOLVE_RE" "$workflow" || grep -qE "$IN_REPO_HARDEN_RE" "$workflow"; then
		echo "${wf_name}: caller-local ./.github/actions egress paths are forbidden in reusables" >&2
		violations=$((violations + 1))
	fi
}

# The one step that may come before harden-runner: the stop on GitHub Enterprise
# Server (#2102), and only as server_stop.py writes it, compared as a whole.
# Prints `file<TAB>first line<TAB>last line` per such step.
_generated_stops() {
	local python
	for python in python3 "$REPO_ROOT/.venv/bin/python"; do
		if "$python" -c 'import yaml' 2>/dev/null; then
			WORKFLOWS_DIR="$WORKFLOWS_DIR" "$python" \
				"$REPO_ROOT/scripts/ci/bootstrap/sync_inline_blocks.py" --server-stops
			return
		fi
	done
	echo "validate-harden-runner-action-ref: needs python3 with PyYAML to compare the server stop" >&2
	return 1
}

GENERATED_STOPS=""
if grep -rqF 'lgtm-ci-server-stop:begin' "$WORKFLOWS_DIR"; then
	GENERATED_STOPS="$(_generated_stops)"
fi

_check_harden_is_first_step() {
	local workflow="$1"
	local wf_name="${workflow##*/}"
	local stops
	stops="$(awk -F'\t' -v wf="$wf_name" '$1 == wf { printf "%s-%s ", $2, $3 }' <<<"$GENERATED_STOPS")"

	# step-security/harden-runner pre installs a stub policy at job start; its
	# main step must run before any network (checkout). Require it as the first
	# step in every job that hardens, after the generated server stop at most.
	while IFS= read -r msg; do
		[[ -z "$msg" ]] && continue
		echo "$msg" >&2
		violations=$((violations + 1))
	done < <(
		awk -v wf="$wf_name" -v stops="$stops" '
			BEGIN {
				count = split(stops, range, " ")
				for (i = 1; i <= count; i++) {
					split(range[i], line, "-")
					for (n = line[1]; n <= line[2]; n++) skip[n] = 1
				}
				in_jobs = 0
				in_steps = 0
				job_indent = -1
				step_count = 0
				first_is_harden = 0
				job_has_harden = 0
				job_name = ""
			}
			function flush_job() {
				if (job_has_harden && step_count > 0 && !first_is_harden) {
					print wf ": job '" job_name "' must start with step-security/harden-runner (pre installs agent; main must run before checkout)"
				}
				in_steps = 0
				step_count = 0
				first_is_harden = 0
				job_has_harden = 0
			}
			NR in skip { next }
			/^jobs:/ { in_jobs = 1; next }
			!in_jobs { next }
			{
				if ($0 ~ /^ +(["\047][^"\047]*["\047]|[a-zA-Z_][a-zA-Z0-9_-]*): *$/) {
					lead = $0
					sub(/[^ ].*$/, "", lead)
					if (job_indent < 0) { job_indent = length(lead) }
					if (length(lead) == job_indent) {
						flush_job()
						job_name = $0
						sub(/^ +/, "", job_name)
						sub(/: *$/, "", job_name)
						next
					}
				}
			}
			/^[[:space:]]+steps:[[:space:]]*$/ {
				in_steps = 1
				step_count = 0
				first_is_harden = 0
				job_has_harden = 0
				next
			}
			in_steps && /^[[:space:]]+- name:/ {
				step_count++
				next
			}
			in_steps && /^[[:space:]]+- uses:/ {
				step_count++
				if (step_count == 1 && $0 ~ /step-security\/harden-runner@/) {
					first_is_harden = 1
					job_has_harden = 1
				}
				next
			}
			in_steps && /^[[:space:]]+uses:[[:space:]]+step-security\/harden-runner@/ {
				job_has_harden = 1
				if (step_count == 1) {
					first_is_harden = 1
				}
				next
			}
			END { flush_job() }
		' "$workflow"
	)
}
while IFS= read -r -d '' file; do
	line_num=0
	while IFS= read -r line || [[ -n "$line" ]]; do
		line_num=$((line_num + 1))
		if [[ "$line" =~ $REMOTE_EGRESS_RE ]]; then
			echo "$file:$line_num: do not use remote lgtm-hq/lgtm-ci egress action refs (use .lgtm-ci-tooling checkout + direct step-security/harden-runner)" >&2
			echo "  $line" >&2
			violations=$((violations + 1))
		fi
		if [[ "$line" == *".lgtm-ci-egress"* ]]; then
			echo "$file:$line_num: remove .lgtm-ci-egress workaround" >&2
			violations=$((violations + 1))
		fi
		if [[ "$line" =~ $TOOLING_HARDEN_RE ]] || [[ "$line" =~ $IN_REPO_HARDEN_RE ]]; then
			echo "$file:$line_num: do not use local harden-runner action path; use step-security/harden-runner@${HARDEN_SHA}" >&2
			echo "  $line" >&2
			violations=$((violations + 1))
		fi
		if [[ "$line" =~ $ANY_STEP_SECURITY_HARDEN_RE ]] && ! [[ "$line" =~ $STEP_SECURITY_HARDEN_RE ]]; then
			echo "$file:$line_num: step-security/harden-runner must be pinned to ${HARDEN_SHA} # ${HARDEN_TAG}" >&2
			echo "  $line" >&2
			violations=$((violations + 1))
		fi
	done <"$file"
done < <(find "$WORKFLOWS_DIR" -name 'reusable-*.yml' -print0)

while IFS= read -r -d '' workflow; do
	[[ -f "$workflow" ]] || continue
	wf_name="${workflow##*/}"
	_check_checkout_and_harden "$workflow"
	_check_harden_is_first_step "$workflow"

	if grep -qE "$TOOLING_RESOLVE_RE" "$workflow" || grep -qE '\.github/actions/(harden-runner|resolve-egress-allowlist)[[:space:]]*(#.*)?$' "$workflow"; then
		echo "${wf_name}: references the removed resolve-egress-allowlist / bundled harden-runner composite (#913)" >&2
		violations=$((violations + 1))
	fi
	if ! grep -qE "$ANY_STEP_SECURITY_HARDEN_RE" "$workflow"; then
		# Some reusables may not harden (nested-only callers); skip only if
		# they also lack checkout-and-harden.
		if grep -qE "$TOOLING_CAH_RE" "$workflow"; then
			echo "${wf_name}: uses checkout-and-harden but missing step-security/harden-runner@${HARDEN_SHA}" >&2
			violations=$((violations + 1))
		fi
		continue
	fi

	if grep -qE "$IN_REPO_RESOLVE_RE" "$workflow" || grep -qE "$IN_REPO_HARDEN_RE" "$workflow"; then
		echo "${wf_name}: caller-local ./.github/actions egress paths are forbidden in reusables" >&2
		violations=$((violations + 1))
	fi
	_check_job_egress_order "$workflow"
	_check_harden_with_blocks "$workflow"
done < <(discover_reusable_workflows)

_check_release_two_phase_sparse "$WORKFLOWS_DIR/reusable-release-auto-tag.yml"
_check_release_two_phase_sparse "$WORKFLOWS_DIR/reusable-release-version-pr.yml"

if [[ $violations -gt 0 ]]; then
	exit 1
fi

echo "All reusables use direct step-security/harden-runner@${HARDEN_SHA}"

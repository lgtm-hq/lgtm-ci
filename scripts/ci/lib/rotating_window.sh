#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: A bounded window over a list that moves on each scheduled tick,
#          so a per-tick limit never starves the items after it (#1763).
#
# Usage:
#   source "$SCRIPT_DIR/../lib/rotating_window.sh"
#   rotating_window "$GITHUB_RUN_NUMBER" 20 "${items[@]}"   # one per line
#   rotating_window_start "$GITHUB_RUN_NUMBER" 20 "${#items[@]}"

[[ -n "${_LGTM_CI_ROTATING_WINDOW_LOADED:-}" ]] && return 0
readonly _LGTM_CI_ROTATING_WINDOW_LOADED=1

# rotating_window_start <tick> <max> <count>: print the 0-based position the
# window of tick <tick> starts at: ((tick - 1) * max) mod count. Consecutive
# ticks start <max> apart, so every item is in a window within
# ceil(count / max) ticks while the list holds still.
rotating_window_start() {
	printf '%s\n' "$(((($1 - 1) * $2) % $3))"
}

# rotating_window <tick> <max> <item>...: print the items one per line, all
# of them when there are at most <max>, otherwise <max> consecutive ones
# (wrapping) from rotating_window_start. Prints nothing for no items.
rotating_window() {
	local tick="$1" max="$2" count i start
	shift 2
	count=$#
	((count > 0)) || return 0
	local -a items=("$@")
	if ((count <= max)); then
		printf '%s\n' "${items[@]}"
		return 0
	fi
	start="$(rotating_window_start "$tick" "$max" "$count")"
	for ((i = 0; i < max; i++)); do
		printf '%s\n' "${items[(start + i) % count]}"
	done
}

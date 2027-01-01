#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Dispatch Docker build action steps to per-step scripts in docker/
#
# Required environment variables:
#   STEP - Which step to run: setup, build, push, verify-push,
#          image-name, parse-tags, summary,
#          set-output-digest, classify, record-digest, smoke-test, smoke-test-local,
#          health-check, health-check-local, resolve-local-health-check-image,
#          resolve-local-scan-image, sign-image,
#          merge-manifests, verify-published, summarize-blocked-egress
#
# Each step's environment variable contract is documented in the corresponding
# scripts/ci/actions/docker/<step>.sh script. The smoke-test and
# smoke-test-local steps share docker/smoke-test.sh via LOCAL=true/false.

set -euo pipefail

: "${STEP:?STEP is required}"

# Source common action libraries
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
# shellcheck source=../lib/actions.sh
source "$SCRIPT_DIR/../lib/actions.sh"

# Print the name of the image in lower case: registries know no other (#2223). The
# repository's name, which is the default, comes with the capitals of its owner.
docker_image_name() {
	local given="${1:-${GITHUB_REPOSITORY:-}}" name
	name=$(tr '[:upper:]' '[:lower:]' <<<"$given")
	[[ "$name" == "$given" ]] || log_info "Names of images are in lower case, so $given is $name"
	printf '%s' "$name"
}

# Only for the steps that set it: elsewhere IMAGE_NAME may be a variable of the caller's job.
case "$STEP" in
image-name | build | verify-push | record-digest | smoke-test | health-check | \
	merge-manifests | verify-published | sign-image | summary)
	IMAGE_NAME=$(docker_image_name "${IMAGE_NAME:-}")
	;;
esac

case "$STEP" in
image-name) set_github_output name "$IMAGE_NAME" ;;

setup | build | push | verify-push | parse-tags | set-output-digest | classify | \
	record-digest | resolve-local-health-check-image | resolve-local-scan-image | \
	health-check | health-check-local | merge-manifests | verify-published | \
	sign-image | summary | summarize-blocked-egress | enforce-evidence)
	# shellcheck disable=SC1090
	source "$SCRIPT_DIR/docker/${STEP}.sh"
	;;

smoke-test | smoke-test-local)
	if [[ "$STEP" == smoke-test ]]; then export LOCAL=false; else export LOCAL=true; fi
	# shellcheck source=docker/smoke-test.sh
	source "$SCRIPT_DIR/docker/smoke-test.sh"
	;;

*)
	die_unknown_step "$STEP"
	;;
esac

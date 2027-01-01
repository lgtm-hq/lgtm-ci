#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Contract tests for the split multi-arch Docker path: the facade
#          reusable-docker-multiplatform.yml (#381) and, since #1081, the
#          read-only reusable-docker-multiplatform-validate.yml and the
#          internal reusable-docker-multiplatform-publish.yml it calls.

load "../../helpers/fake_registry"
load "../../helpers/common"
load "../../helpers/github_env"
load "../../helpers/health_mocks"
load "../../helpers/mocks"

WORKFLOW="${PROJECT_ROOT}/.github/workflows/reusable-docker-multiplatform.yml"
VALIDATE="${PROJECT_ROOT}/.github/workflows/reusable-docker-multiplatform-validate.yml"
PUBLISH="${PROJECT_ROOT}/.github/workflows/reusable-docker-multiplatform-publish.yml"
UNION="${PROJECT_ROOT}/scripts/ci/docs/validate-caller-permissions.py"

# Print the body of one top-level job (from `  <id>:` to the next job).
_job() {
	awk -v id="$2" '
		$0 == "  " id ":" { on = 1; print; next }
		on && /^  [a-z][a-z0-9-]*:$/ { exit }
		on { print }
	' "$1"
}

@test "reusable-docker-multiplatform: all three files require the classify matrix input" {
	local f
	for f in "$WORKFLOW" "$VALIDATE" "$PUBLISH"; do
		run awk '
			/^      matrix:$/ { in_input = 1 }
			in_input && /^        required: true$/ { found = 1; exit }
			in_input && /^      [a-z-]+:$/ && !/^      matrix:$/ { in_input = 0 }
			END { exit !found }
		' "$f"
		assert_success
	done
}

# ---------------------------------------------------------------- facade

@test "reusable-docker-multiplatform: facade delegates on push to validate and publish" {
	run _job "$WORKFLOW" validate
	assert_output --partial 'if: ${{ !inputs.push }}'
	assert_output --partial 'uses: ./.github/workflows/reusable-docker-multiplatform-validate.yml'
	run _job "$WORKFLOW" publish
	assert_output --partial 'if: ${{ inputs.push }}'
	assert_output --partial 'uses: ./.github/workflows/reusable-docker-multiplatform-publish.yml'
	assert_output --partial 'DOCKERHUB_TOKEN: ${{ secrets.DOCKERHUB_TOKEN }}'
	# The facade runs no build steps of its own.
	run grep -c 'docker/build-push-action@' "$WORKFLOW"
	assert_output "0"
}

@test "reusable-docker-multiplatform: facade outputs come from the publish path" {
	run grep -F 'value: ${{ jobs.publish.outputs.tags }}' "$WORKFLOW"
	assert_success
	run grep -F 'value: ${{ jobs.publish.outputs.digest }}' "$WORKFLOW"
	assert_success
}

@test "reusable-docker-multiplatform: facade forwards every input it declares to the files that read it" {
	run python3 -c '
import re, sys
def inputs(path):
    text = open(path).read()
    head = text[: text.index("    outputs:")] if "    outputs:" in text else text[: text.index("\nenv:")]
    return set(re.findall(r"^      ([a-z-]+):\n(?:        #.*\n)?        description:", head, re.M))
facade, validate, publish = (inputs(p) for p in sys.argv[1:4])
text = open(sys.argv[1]).read()
def forwarded(job):
    body = text[text.index("  " + job + ":\n"):]
    body = body[: body.index("    secrets:")] if job == "publish" else body[: body.index("\n\n")]
    return set(re.findall(r"^      ([a-z-]+): \$\{\{ inputs\.\1 \}\}$", body, re.M))
errors = []
if validate - facade or publish - facade:
    errors.append(f"callee inputs the facade lacks: {sorted((validate | publish) - facade)}")
fv, fp = forwarded("validate"), forwarded("publish")
if fv != validate:
    errors.append(f"validate forwarding differs: {sorted(fv ^ validate)}")
if fp != publish:
    errors.append(f"publish forwarding differs: {sorted(fp ^ publish)}")
if facade - validate - publish != {"push"}:
    errors.append(f"facade-only inputs other than push: {sorted(facade - validate - publish)}")
print("\n".join(errors))
sys.exit(1 if errors else 0)
' "$WORKFLOW" "$VALIDATE" "$PUBLISH"
	assert_success
}

@test "reusable-docker-multiplatform: facade uploads validate-path SARIF from its own job" {
	run _job "$WORKFLOW" upload-scan-results
	assert_output --partial 'security-events: write'
	# upload-sarif looks up the workflow run via the Actions API: without
	# actions: read it returns 403 in private repositories (#1310).
	assert_line '      actions: read'
	assert_output --partial 'name: ${{ inputs.artifact-prefix }}-trivy-sarif-${{ matrix.slug }}'
	assert_output --partial 'uses: github/codeql-action/upload-sarif@'
	assert_output --partial 'category: "trivy-${{ matrix.slug }}"'
	# Gating: runs after a failed scan (always()), never without a validate
	# run, and attributes the analysis to the built source.
	assert_output --partial '      always() &&'
	assert_output --partial '!inputs.push &&'
	assert_output --partial '      inputs.scan &&'
	assert_output --partial "needs.validate.result != 'skipped'"
	assert_output --partial "ref: \${{ inputs.source-ref != '' && inputs.source-ref || github.sha }}"
}

@test "reusable-docker-multiplatform: a lost SARIF fails the upload job unless validate was cancelled" {
	# One delayed retry; the retry fails the job unless validate was cancelled.
	run awk '/name: Retry Trivy SARIF artifact/ { on = 1 } on && /continue-on-error:/ { print; exit }' "$WORKFLOW"
	assert_output --partial "continue-on-error: \${{ needs.validate.result == 'cancelled' }}"
	run _job "$WORKFLOW" upload-scan-results
	assert_output --partial "if: steps.fetch.outcome == 'success' || steps.retry.outcome == 'success'"
	assert_output --partial "if: steps.locate.outputs.found == 'true'"
	refute_output --partial "needs.validate.result != 'cancelled'"
}

@test "reusable-docker-multiplatform: artifact-prefix reaches the validate file from both entry points" {
	run grep -c '      artifact-prefix: ${{ inputs.artifact-prefix }}' "$WORKFLOW"
	assert_output "1"
	run grep -c '      artifact-prefix: ${{ inputs.artifact-prefix }}' \
		"${PROJECT_ROOT}/.github/workflows/reusable-docker.yml"
	assert_output "1"
	run grep -F 'run: bash .lgtm-ci-tooling/scripts/ci/actions/validate-artifact-prefix.sh' "$VALIDATE"
	assert_success
}

# ---------------------------------------------------------------- validate

@test "reusable-docker-multiplatform-validate: read-only union, no push input, no registry login" {
	run python3 "$UNION" --union reusable-docker-multiplatform-validate.yml
	assert_success
	assert_output "contents: read"
	run grep -E '^      (push|tags|provenance|sbom|cosign-sign):$' "$VALIDATE"
	assert_failure
	# The read-only tooling token (#1451) and the tooling App pair (#1622)
	# are the only secrets it may name.
	run grep -E 'inputs\.push|docker-auth$' "$VALIDATE"
	assert_failure
	run bash -c "grep -oE 'secrets\\.[A-Za-z0-9_]+' \"\$1\" | sort -u" _ "$VALIDATE"
	assert_output "$(printf '%s\n' \
		secrets.LGTM_CI_TOOLING_APP_CLIENT_ID \
		secrets.LGTM_CI_TOOLING_APP_PRIVATE_KEY \
		secrets.LGTM_CI_TOOLING_TOKEN)"
}

@test "reusable-docker-multiplatform-validate: builds without pushing and loads only when needed" {
	run _job "$VALIDATE" build-per-platform
	assert_output --partial '          push: false'
	assert_output --partial "\${{ inputs.health-check-cmd != '' || inputs.validate-on-pr || inputs.scan }}"
	assert_output --partial "format('{0}/{1}:validate-{2}', inputs.registry"
	assert_output --partial '          sbom: false'
	refute_output --partial 'type=registry,ref={0}-{1},mode=max'
}

@test "reusable-docker-multiplatform-validate: Trivy SARIF leaves as an artifact, not a code-scanning upload" {
	run grep -F 'upload-sarif' "$VALIDATE"
	assert_failure
	run _job "$VALIDATE" build-per-platform
	assert_output --partial 'name: ${{ inputs.artifact-prefix }}-trivy-sarif-${{ matrix.slug }}'
	# Every scanned leg uploads an artifact (SARIF or a no-sarif marker).
	assert_output --partial 'MODE: stage'
	assert_output --partial 'if-no-files-found: error'
}

@test "reusable-docker-multiplatform-validate: summary needs only the build job" {
	run _job "$VALIDATE" summary-validate
	assert_output --partial '    needs: build-per-platform'
	assert_output --partial 'inputs.validate-on-pr'
	run grep -E '^  (verify-per-platform|health-check-per-platform|merge|scan):$' "$VALIDATE"
	assert_failure
}

# ---------------------------------------------------------------- publish

@test "reusable-docker-multiplatform-publish: per-platform jobs use static display names" {
	run grep -F 'name: Docker build per platform' "$PUBLISH"
	assert_success
	run grep -F 'name: Docker build per platform' "$VALIDATE"
	assert_success
	run grep -F 'name: Docker verify per platform' "$PUBLISH"
	assert_success
	run grep -F 'name: Docker health check per platform' "$PUBLISH"
	assert_success
}

@test "reusable-docker-multiplatform-publish: preserves the build-<run_id>-<slug> staging tag scheme" {
	# The per-platform staging tags are the merged index's child manifests and
	# a separate pruner depends on this exact naming — do not change it.
	# yamllint disable-line rule:line-length
	run grep -F "format('{0}/{1}:build-{2}-{3}', inputs.registry, inputs.image-name || github.repository, github.run_id, matrix.slug)" "$PUBLISH"
	assert_success
}

@test "reusable-docker-multiplatform: both build files pass the target input to build-push-action" {
	local f
	for f in "$VALIDATE" "$PUBLISH"; do
		run grep -cE '^[[:space:]]+target: \$\{\{ inputs\.target \}\}$' "$f"
		assert_success
		assert_output "1"
	done
}

@test "reusable-docker-multiplatform-publish: every push attaches an SBOM and provenance (#963)" {
	run _job "$PUBLISH" build-per-platform
	assert_output --partial '          push: true'
	assert_output --partial '          sbom: true'
	assert_output --partial '          load: false'
	assert_output --partial 'STEP: enforce-evidence'
	# The merge attestation runs on every publish: no if: guard on it.
	run awk '
		/^  merge:$/ { in_job = 1 }
		in_job && /name: Generate artifact attestation/ { in_step = 1; found = 1; next }
		in_step && /^        if:/ { bad = 1; exit }
		in_step && /^      - name:/ { in_step = 0 }
		END { exit (bad || !found) }
	' "$PUBLISH"
	assert_success
}

@test "reusable-docker-multiplatform-publish: no validate-path or push input remains" {
	run grep -E '^      (push|validate-on-pr):$|inputs\.push|inputs\.validate-on-pr' "$PUBLISH"
	assert_failure
	run grep -F ':validate-' "$PUBLISH"
	assert_failure
}

@test "reusable-docker-multiplatform-publish: merge job gates on health-check-per-platform success" {
	run grep -F 'needs.health-check-per-platform.result ==' "$PUBLISH"
	assert_success
}

@test "reusable-docker-multiplatform-publish: health-check-per-platform waits for verify-per-platform" {
	run awk '
		/name: Docker health check per platform/ { in_job = 1 }
		in_job && /needs: \[build-per-platform, verify-per-platform\]/ { found = 1; exit }
		END { exit !found }
	' "$PUBLISH"
	assert_success
}

@test "reusable-docker-multiplatform-publish: merge-manifests runs a non-skippable verify-published gate" {
	# The published index must be pulled back from the registry and verified;
	# a dangling index (children 404) must fail the release, not publish green.
	run grep -F 'STEP: verify-published' "$PUBLISH"
	assert_success
	run awk '
		/^  merge:/ { in_job = 1 }
		in_job && /^  [a-z].*:$/ && $0 !~ /^  merge:/ { in_job = 0 }
		in_job && /name: Verify published manifest/ { in_step = 1; found = 1; next }
		in_step && /^        if:/ { bad = 1; exit }
		in_step && /^      - name:/ { in_step = 0 }
		END { exit (bad || !found) }
	' "$PUBLISH"
	assert_success
}

@test "reusable-docker-multiplatform: no file deletes staging manifests (they are index children)" {
	local f
	for f in "$WORKFLOW" "$VALIDATE" "$PUBLISH"; do
		run grep -F 'STEP: cleanup-staging' "$f"
		assert_failure
		run grep -F 'Delete staging manifests' "$f"
		assert_failure
	done
}

# Render the actual name from each job with the record step's image ID.
# The build matrix exports the same ID from every leg.
_artifact_name() {
	local job="$1" id="$2" slug="$3" template
	template=$(_job "$PUBLISH" "$job" | sed -n 's/^          name: \(staging-digest-.*\)$/\1/p')
	local step='${{ steps.record.outputs.image-id }}'
	local needs='${{ needs.build-per-platform.outputs.image-id }}'
	local platform='${{ matrix.slug }}'
	if [[ "$job" == build-per-platform ]]; then
		template=${template/"$step"/"$id"}
	else
		template=${template/"$needs"/"$id"}
	fi
	printf '%s\n' "${template/"$platform"/"$slug"}"
}

@test "reusable-docker-multiplatform-publish: upload and both readers agree per image and platform" {
	local image id slug name job names=""
	setup_github_env
	# These two paths collapse to the same slug if "/" becomes "-".
	for image in org/api-v2 org-api/v2; do
		: >"$GITHUB_OUTPUT"
		run env STEP=record-digest REGISTRY=registry.example:5000 IMAGE_NAME="$image" \
			DIGEST="sha256:$(printf '%064d' 1)" DIGEST_FILE="$BATS_TEST_TMPDIR/digest.txt" \
			bash "$PROJECT_ROOT/scripts/ci/actions/build-docker.sh"
		assert_success
		id=$(get_github_output image-id)
		for slug in linux-amd64 linux-arm64; do
			name=$(_artifact_name build-per-platform "$id" "$slug")
			assert_equal "$name" "staging-digest-$id-$slug"
			assert_equal "$(_artifact_name verify-per-platform "$id" "$slug")" "$name"
			assert_equal "$(_artifact_name health-check-per-platform "$id" "$slug")" "$name"
			[[ " $names " != *" $name "* ]]
			names="$names $name"
		done
	done
	run _job "$PUBLISH" build-per-platform
	assert_output --partial 'id: record'
	assert_output --partial 'REGISTRY: ${{ inputs.registry }}'
	assert_output --partial 'IMAGE_NAME: ${{ inputs.image-name || github.repository }}'
	assert_output --partial 'image-id: ${{ steps.record.outputs.image-id }}'
	assert_output --partial 'overwrite: true'
	assert_output --partial 'uses: actions/upload-artifact@'
	for job in verify-per-platform health-check-per-platform; do
		run _job "$PUBLISH" "$job"
		assert_output --partial 'uses: actions/download-artifact@'
	done
}

# One run-wide artifact store. Upload all four records before either caller
# downloads, so a platform-only key deterministically loses the first image.
_publish_two_images() {
	local gate="$1" reader="$2" image slug name id expected records
	local script="$PROJECT_ROOT/scripts/ci/actions/build-docker.sh"
	require_bash4
	setup_github_env
	_install_health_mocks
	export REGISTRY=registry.example:5000 RUN_ID="$GITHUB_RUN_ID"
	export PLATFORMS=linux/amd64,linux/arm64 PUSH=true
	export DIGEST_FILE="$BATS_TEST_TMPDIR/digest.txt"
	cd "$BATS_TEST_TMPDIR"
	if [[ "$gate" == smoke-test ]]; then
		export SMOKE_TEST_SCRIPT=smoke.sh
		printf '%s\n' '#!/usr/bin/env bash' 'echo "$IMAGE $PLATFORM" >> checked' >smoke.sh
	else
		export HEALTH_CHECK_CMD='echo "$IMAGE $PLATFORM" >> checked' HEALTH_CHECK_PORT=8080
	fi
	run env STEP=classify "$MODERN_BASH" "$script"
	assert_success
	assert_github_output use-split true
	MATRIX=$(get_github_output matrix)
	export MATRIX
	local n=0
	for image in org/api org/web; do
		for slug in linux-amd64 linux-arm64; do
			n=$((n + 1))
			: >"$GITHUB_OUTPUT"
			run env STEP=record-digest IMAGE_NAME="$image" DIGEST="sha256:$(printf '%064d' "$n")" bash "$script"
			assert_success
			id=$(get_github_output image-id)
			printf '%s' "$id" >"${image#*/}.id"
			name=$(_artifact_name build-per-platform "$id" "$slug")
			cp "$DIGEST_FILE" "$name"
			printf 'pull --platform %s %s/%s@sha256:%064d\n' "${slug/-//}" "$REGISTRY" "$image" "$n" >>registry
		done
	done
	# Reject a pull unless that repository owns the requested platform digest.
	mock_command_multi docker '
		pull*) grep -Fx "$*" registry ;;
		run*) echo container ;;
		logs*|rm*) exit 0 ;;
		*create\ --dry-run*) echo "$*" ;;
		*create\ *--metadata-file*)
			echo "$*" >> published
			printf "{\"containerimage.descriptor\":{\"digest\":\"sha256:%s\"}}" \
				"$(printf "%s" "buildx imagetools create --dry-run ${*: -2}" | { sha256sum 2>/dev/null || shasum -a 256; } | cut -d" " -f1)" >"$7" ;;
		*inspect*) echo "ERROR: $4: not found" >&2; exit 1 ;;
		*) exit 1 ;;'
	for image in org/api org/web; do
		export IMAGE_NAME="$image" TARGET_TAGS="$REGISTRY/$image:release"
		id=$(cat "${image#*/}.id")
		for slug in linux-amd64 linux-arm64; do
			name=$(_artifact_name "$reader" "$id" "$slug")
			cp "$name" "$DIGEST_FILE"
			run env STEP="$gate" PLATFORM="${slug/-//}" bash "$script"
			assert_success
		done
		# The join gets all of its image's artifacts.
		records=()
		for slug in linux-amd64 linux-arm64; do
			name=$(_artifact_name "$reader" "$id" "$slug")
			records+=("$name=$(cat "$name")")
		done
		lay_out digests "${records[@]}"
		run env STEP=merge-manifests IMAGE_ID="$id" DIGEST_DIR=digests bash "$script"
		assert_success
		# Joined are exactly the two digests that were checked before.
		expected=$(sed -n "s#^pull --platform [^ ]* \($REGISTRY/$image@.*\)#\1#p" registry | paste -sd' ' -)
		run grep -cF -- "--tag $TARGET_TAGS $expected" published
		assert_output 1
	done
	run awk '{print $4, $3}' registry
	assert_success
	assert_equal "$(cat checked)" "$output"
}

@test "two images publish in one split run with smoke-test-script" {
	_publish_two_images smoke-test verify-per-platform
}

@test "two images publish in one split run with health-check-cmd" {
	_publish_two_images health-check health-check-per-platform
}

@test "reusable-docker-multiplatform-publish: everything after the join uses its digest" {
	run _job "$PUBLISH" merge
	assert_output --partial $'name: Create multi-arch manifest\n        id: metadata'
	# Output of the job, verification, attestation, signature and summary.
	run grep -c 'steps.metadata.outputs.digest' <<<"$output"
	assert_output 5
	run grep -F 'STEP: metadata' "$PUBLISH"
	assert_failure
}

@test "reusable-docker-multiplatform-publish: scan job scans the merged digest" {
	run grep -F 'needs.merge.outputs.digest }}' "$PUBLISH"
	assert_success
}

@test "reusable-docker-multiplatform-publish: scan job authenticates before Trivy pull" {
	run awk '
		/^  scan:/ { in_job = 1 }
		in_job && /^  [a-z]/ { if (!/^  scan:/) in_job = 0 }
		in_job && /sparse-checkout-extra:/ { saw_extra = 1 }
		in_job && /scripts\/ci\// { saw_scripts = 1 }
		in_job && /\.github\/actions\/docker-auth/ { saw_sparse = 1 }
		in_job && /name: Docker registry auth/ { saw_auth = 1 }
		in_job && /uses: \.\/\.lgtm-ci-tooling\/\.github\/actions\/docker-auth/ { saw_uses = 1 }
		in_job && /packages: read/ { saw_packages = 1 }
		END { exit !(saw_extra && saw_scripts && saw_sparse && saw_auth && saw_uses && saw_packages) }
	' "$PUBLISH"
	assert_success
}

@test "reusable-docker-multiplatform-publish: registry logins use the docker-auth composite" {
	run grep -cF 'uses: ./.lgtm-ci-tooling/.github/actions/docker-auth' "$PUBLISH"
	assert_success
	# build-per-platform, verify-per-platform, health-check-per-platform, merge, scan.
	assert_output "5"
}

@test "reusable-docker-multiplatform: free-disk-space and resource-monitor run on both build jobs" {
	local f
	for f in "$VALIDATE" "$PUBLISH"; do
		run awk '
			/^  build-per-platform:/ { in_job = 1 }
			in_job && /^  [a-z].*:$/ && $0 !~ /^  build-per-platform:/ { in_job = 0 }
			in_job && /name: Checkout and harden/ { cah = NR }
			in_job && /name: Free disk space/ { free = NR }
			in_job && /name: Start resource monitor/ { start = NR }
			in_job && /uses: docker\/build-push-action@/ { build = NR }
			in_job && /name: Dump resource monitor/ { dump = NR }
			in_job && /if: inputs\.free-disk-space && runner\.environment == .github-hosted./ {
				free_if = 1
			}
			in_job && /if: inputs\.resource-monitor/ && $0 !~ /always/ { start_if = 1 }
			in_job && /if: always\(\) && inputs\.resource-monitor/ { dump_if = 1 }
			in_job && /name: Start resource monitor/ { in_start = 1 }
			in_start && /continue-on-error: true/ { start_coe = 1 }
			in_start && /^      - name: / && $0 !~ /Start resource monitor/ { in_start = 0 }
			in_job && /scripts\/ci\/docker\/free-disk-space\.sh/ { free_script = 1 }
			in_job && /scripts\/ci\/actions\/resource-monitor\.sh start/ { start_script = 1 }
			in_job && /scripts\/ci\/actions\/resource-monitor\.sh dump/ { dump_script = 1 }
			END {
				exit !(cah && free && start && build && dump &&
					cah < free && free < start && start < build && build < dump &&
					free_if && start_if && dump_if && start_coe &&
					free_script && start_script && dump_script)
			}
		' "$f"
		assert_success
	done
}

@test "reusable-docker-multiplatform: the two build jobs share every step outside the push/validate boundary" {
	# Drift guard: the validate and publish build jobs were split from one job
	# (#1081). Steps that do not depend on push must stay identical.
	run python3 -c '
import re, sys
def steps(path):
    text = open(path).read()
    job = text[text.index("  build-per-platform:\n"):]
    job = job[: re.search(r"^  (?!build-per-platform:)[a-z][a-z0-9-]*:$|^  # ", job[3:], re.M).start() + 3]
    parts = re.split(r"^(?=      - name: )", job, flags=re.M)[1:]
    return {p.splitlines()[0]: p for p in parts}
v, p = steps(sys.argv[1]), steps(sys.argv[2])
shared = ["Harden runner", "Fail on unknown egress-preset", "Checkout repository",
          # "Checkout and harden" differs on purpose: only publish checks out the
          # docker-auth composite it logs in with.
          "Checkout lgtm-ci tooling", "Free disk space",
          "Start resource monitor", "Setup QEMU", "Setup Docker Buildx",
          "Extract metadata", "Summarize blocked egress", "Dump resource monitor"]
# Only publish has the Enterprise Server stop (#2102), and steps that heed it.
guard = " && steps.server-stop.outcome != \x27failure\x27"
p = {name: step.replace(guard, "") for name, step in p.items()}
bad = [n for n in shared if v.get("      - name: " + n) != p.get("      - name: " + n)]
print(bad)
sys.exit(1 if bad else 0)
' "$VALIDATE" "$PUBLISH"
	assert_success
	assert_output "[]"
}

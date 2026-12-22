#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Runner expressions and workflow text intentionally use literal quotes.
# shellcheck disable=SC2016
# Purpose: Contract tests for reusable-sbom workflow inputs and scan wiring (#480)

load "../../helpers/common"

WORKFLOW="${PROJECT_ROOT}/.github/workflows/reusable-sbom.yml"
UPLOAD_WORKFLOW="${PROJECT_ROOT}/.github/workflows/reusable-sbom-release-upload.yml"

@test "reusable-sbom: fail-on-severity defaults to critical" {
	run awk '/^      fail-on-severity:$/{show=1;next} show&&/^      [a-z]/ {exit} show{print}' \
		"$WORKFLOW"
	assert_success
	assert_output --partial 'default: "critical"'
}

@test "reusable-sbom: scan-vulnerabilities defaults to true" {
	run awk '/^      scan-vulnerabilities:$/{show=1;next} show&&/^      [a-z]/ {exit} show{print}' \
		"$WORKFLOW"
	assert_success
	assert_output --partial 'default: true'
}

@test "reusable-sbom: egress-preset defaults to sbom" {
	run awk '/^      egress-preset:$/{show=1;next} show&&/^      [a-z]/ {exit} show{print}' \
		"$WORKFLOW"
	assert_success
	assert_output --partial 'default: "sbom"'
}

@test "reusable-sbom: scan step passes fail-on from fail-on-severity input" {
	run awk '
		/^  sbom:/ { in_job = 1; scan = 0 }
		/^  [a-zA-Z0-9_-]+:/ && !/^  sbom:/ { in_job = 0; scan = 0 }
		in_job && scan && /^[[:space:]]+- name:/ { scan = 0 }
		in_job && /- name: Scan vulnerabilities/ { scan = 1 }
		in_job && scan && /fail-on: \$\{\{ inputs\.fail-on-severity \}\}/ { found = 1; exit }
		END { exit !found }
	' "$WORKFLOW"
	assert_success
}

@test "reusable-sbom: scan step is gated on scan-vulnerabilities" {
	run awk '
		/^  sbom:/ { in_job = 1; scan = 0 }
		/^  [a-zA-Z0-9_-]+:/ && !/^  sbom:/ { in_job = 0; scan = 0 }
		in_job && scan && /^[[:space:]]+- name:/ { scan = 0 }
		in_job && /- name: Scan vulnerabilities/ { scan = 1 }
		in_job && scan && /if: inputs\.scan-vulnerabilities/ { found = 1; exit }
		END { exit !found }
	' "$WORKFLOW"
	assert_success
}

@test "reusable-sbom: generation job uses contents: read" {
	run awk '
		/^  sbom:/ { in_job = 1 }
		/^  [a-zA-Z0-9_-]+:/ && !/^  sbom:/ { in_job = 0 }
		in_job && /^    permissions:/ { perms = 1 }
		in_job && perms && /^      contents: read$/ { found = 1; exit }
		in_job && perms && /^    [a-z]/ && !/^    permissions:/ { perms = 0 }
		END { exit !found }
	' "$WORKFLOW"
	assert_success
}

# The release-asset upload moved into its own workflow (#770) so that scan-mode
# callers stop granting contents:write. The scope it needs did not change — only
# which file declares it, and therefore who has to grant it.
@test "reusable-sbom-release-upload: upload job uses contents: write" {
	run awk '
		/^  upload-release-assets:/ { in_job = 1 }
		/^  [a-zA-Z0-9_-]+:/ && !/^  upload-release-assets:/ { in_job = 0 }
		in_job && /^    permissions:/ { perms = 1 }
		in_job && perms && /^      contents: write$/ { found = 1; exit }
		in_job && perms && /^    [a-z]/ && !/^    permissions:/ { perms = 0 }
		END { exit !found }
	' "$UPLOAD_WORKFLOW"
	assert_success
}

@test "reusable-sbom-release-upload: uploads the downloaded artifact to the release" {
	run grep -F 'scripts/ci/actions/upload-sbom-release-assets.sh' "$UPLOAD_WORKFLOW"
	assert_success
	run grep -F 'SBOM_ARTIFACT_DIR: sbom-artifact' "$UPLOAD_WORKFLOW"
	assert_success
	# The download path and the script's input directory must be the same
	# string, or the upload finds an empty directory and fails at release time.
	run grep -F 'path: sbom-artifact' "$UPLOAD_WORKFLOW"
	assert_success
}

# The upload job is gone from reusable-sbom.yml, not merely disabled: a job left
# behind would keep contents:write in the caller union no matter what its `if:`
# says, which is the whole failure mode #737 documented.
@test "reusable-sbom: no upload-release-assets job survives" {
	run grep -q '^  upload-release-assets:' "$WORKFLOW"
	assert_failure
}

@test "reusable-sbom: upload-release-assets input is accepted but inert" {
	# Still accepted: an unknown input to a reusable workflow is a hard
	# startup_failure, so removing it outright would break pinned callers at
	# parse time instead of letting them migrate.
	run awk '/^      upload-release-assets:$/{show=1;next} show&&/^      [a-z]/ {exit} show{print}' \
		"$WORKFLOW"
	assert_success
	assert_output --partial "DEPRECATED"
	# Inert: nothing but the deprecation warning may read it.
	run grep -c 'inputs\.upload-release-assets' "$WORKFLOW"
	assert_success
	[ "$output" -eq 1 ]
	run grep -q 'INPUT_VALUE: ${{ inputs.upload-release-assets }}' "$WORKFLOW"
	assert_success
}

@test "reusable-sbom: generate step disables anchore release asset upload" {
	run awk '
		/^  sbom:/ { in_job = 1; gen = 0 }
		/^  [a-zA-Z0-9_-]+:/ && !/^  sbom:/ { in_job = 0; gen = 0 }
		in_job && /- name: Generate SBOM/ { gen = 1 }
		in_job && gen && /^[[:space:]]+- name:/ && $0 !~ /Generate SBOM/ { gen = 0 }
		in_job && gen && /upload-release-assets: "false"/ { found = 1; exit }
		END { exit !found }
	' "$WORKFLOW"
	assert_success
}

@test "reusable-sbom: mode defaults to report" {
	run awk '/^      mode:$/{show=1;next} show&&/^      [a-z]/ {exit} show{print}' \
		"$WORKFLOW"
	assert_success
	assert_output --partial 'default: "report"'
}

@test "reusable-sbom: formats default to spdx and cyclonedx json" {
	run awk '/^      formats:$/{show=1;next} show&&/^      [a-z]/ {exit} show{print}' \
		"$WORKFLOW"
	assert_success
	assert_output --partial 'default: "spdx-json,cyclonedx-json"'
}

@test "reusable-sbom: sign defaults to true" {
	run awk '/^      sign:$/{show=1;next} show&&/^      [a-z]/ {exit} show{print}' \
		"$WORKFLOW"
	assert_success
	assert_output --partial 'default: true'
}

@test "reusable-sbom: report job skipped in release-assets mode" {
	run awk '
		/^  sbom:/ { in_job = 1 }
		/^  [a-zA-Z0-9_-]+:/ && !/^  sbom:/ { in_job = 0 }
		in_job && /if: inputs\.mode != '\''release-assets'\''/ { found = 1; exit }
		END { exit !found }
	' "$WORKFLOW"
	assert_success
}

# release-assets mode was split too, not left alone (#770). Leaving it would
# have kept contents:write in this workflow's union, so the report-mode caller
# would have gained nothing from splitting the report-mode upload job — the
# union is over ALL jobs in the file, disabled ones included.
@test "reusable-sbom: release-assets job uses contents read and id-token write" {
	run awk '
		/^  release-assets:/ { in_job = 1 }
		/^  [a-zA-Z0-9_-]+:/ && !/^  release-assets:/ { in_job = 0 }
		in_job && /^    permissions:/ { perms = 1 }
		in_job && perms && /^      contents: read$/ { contents = 1 }
		in_job && perms && /^      id-token: write$/ { idtoken = 1 }
		in_job && perms && /^      contents: write$/ { bad = 1 }
		in_job && perms && /^    [a-z]/ && !/^    permissions:/ { perms = 0 }
		END { exit !(contents && idtoken && !bad) }
	' "$WORKFLOW"
	assert_success
}

# The handoff that replaces the in-job `gh release upload`: signing still
# happens here (it needs only id-token), and the signed files leave as an
# artifact under the same name the upload workflow downloads by default.
@test "reusable-sbom: release-assets hands the signed files over as an artifact" {
	run awk '
		/^  release-assets:/ { in_job = 1 }
		/^  [a-zA-Z0-9_-]+:/ && !/^  release-assets:/ { in_job = 0 }
		in_job && /- name: Upload SBOM assets as artifact/ { step = 1; next }
		in_job && step && /^      - name: / { step = 0 }
		in_job && step && /name: \$\{\{ inputs\.artifact-name \}\}/ { named = 1 }
		in_job && step && /path: \$\{\{ steps\.generate\.outputs\.sbom-dir \}\}$/ { path = 1 }
		in_job && step && /if-no-files-found: error/ { fatal = 1 }
		END { exit !(named && path && fatal) }
	' "$WORKFLOW"
	assert_success
	run grep -q 'sign-sbom-release-assets.sh' "$WORKFLOW"
	assert_success
}

@test "reusable-sbom: release-assets uses only files generated in a fresh runner-temp directory (#1960)" {
	# No step reads the checkout's sbom/ directory any more.
	run grep -nE 'SBOM_DIR: sbom$|OUTPUT_DIR: sbom$|subject-path: sbom|path: sbom$' "$WORKFLOW"
	assert_failure
	run grep -F 'OUTPUT_ROOT: ${{ runner.temp }}' "$WORKFLOW"
	assert_success
	# Sign, attach and digest steps get the exact list; attest names those files.
	run grep -cF 'SBOM_FILES: ${{ steps.generate.outputs.sbom-files }}' "$WORKFLOW"
	assert_output "3"
	run grep -F 'subject-path: ${{ steps.generate.outputs.sbom-files }}' "$WORKFLOW"
	assert_success
}

@test "reusable-sbom: release-assets scans the exact tag ref and checks HEAD first (#1960)" {
	run awk '
		/- name: Checkout repository at release tag/ { on = 1 }
		on && /^      - name: / && !/release tag/ { exit }
		on { print }
	' "$WORKFLOW"
	assert_output --partial "format('refs/tags/{0}', inputs.release-tag)"
	refute_output --partial 'ref: ${{ inputs.release-tag }}'
	# check-tag runs after the tooling checkout and before anything is generated.
	run awk '
		/- name: Checkout and harden$/ { tooling = NR }
		/- name: Check release tag commit$/ { check = NR }
		/- name: Generate multi-format SBOMs$/ { generate = NR }
		END { exit !(tooling && tooling < check && check < generate) }
	' "$WORKFLOW"
	assert_success
	run grep -F 'sbom_release_mode.py check-tag' "$WORKFLOW"
	assert_success
}

@test "reusable-sbom-release-upload: artifact-name default matches the producer" {
	run awk '/^      artifact-name:$/{show=1;next} show&&/^      [a-z]/ {exit} show{print}' \
		"$UPLOAD_WORKFLOW"
	assert_success
	assert_output --partial 'default: "sbom"'
	run awk '/^      artifact-name:$/{show=1;next} show&&/^      [a-z]/ {exit} show{print}' \
		"$WORKFLOW"
	assert_success
	assert_output --partial 'default: "sbom"'
}

@test "reusable-sbom: release-assets job gated on mode" {
	run awk '
		/^  release-assets:/ { in_job = 1 }
		/^  [a-zA-Z0-9_-]+:/ && !/^  release-assets:/ { in_job = 0 }
		in_job && /if: inputs\.mode == '\''release-assets'\''/ { found = 1; exit }
		END { exit !found }
	' "$WORKFLOW"
	assert_success
}

@test "reusable-sbom: validate job invokes validate-sbom-mode.sh" {
	run grep -F 'scripts/ci/actions/validate-sbom-mode.sh' "$WORKFLOW"
	assert_success
}

# The release-asset write is the one thing this workflow must no longer do: a
# surviving invocation would mean a job in it still needs contents:write.
@test "reusable-sbom: no job invokes upload-sbom-release-assets.sh" {
	run grep -q 'scripts/ci/actions/upload-sbom-release-assets.sh' "$WORKFLOW"
	assert_failure
}

# #1750: the uploader's new inputs, their safe defaults, and that each one
# reaches both the pre-download input check and the upload script.
@test "reusable-sbom-release-upload: #1750 inputs are optional with documented defaults" {
	local input
	for input in artifact-id expected-files expected-digests source-run-id producer-sha; do
		run awk -v key="      ${input}:" '$0 == key {show=1;next} show&&/^      [a-z]/ {exit} show{print}' \
			"$UPLOAD_WORKFLOW"
		assert_success
		assert_output --partial 'type: string'
		assert_output --partial 'default: ""'
	done
	for input in replace-existing-assets require-expected-digests; do
		run awk -v key="      ${input}:" '$0 == key {show=1;next} show&&/^      [a-z]/ {exit} show{print}' \
			"$UPLOAD_WORKFLOW"
		assert_output --partial 'type: boolean'
		assert_output --partial 'default: false'
	done
}

# Prints the body of the named step, up to the next step.
_upload_step() {
	awk -v step="      - name: $1" '
		$0 == step { show = 1; print; next }
		show && /^      - name: / { exit }
		show { print }
	' "$UPLOAD_WORKFLOW"
}

@test "reusable-sbom-release-upload: #1750 inputs reach the input check and the upload script" {
	local step env_line
	for step in "Check SBOM upload inputs" "Upload SBOM to GitHub Release"; do
		run _upload_step "$step"
		assert_success
		for env_line in \
			'SOURCE_RUN_ID: ${{ inputs.source-run-id }}' \
			'PRODUCER_SHA: ${{ inputs.producer-sha }}' \
			'ARTIFACT_ID: ${{ inputs.artifact-id }}' \
			'EXPECTED_FILES: ${{ inputs.expected-files }}' \
			'EXPECTED_DIGESTS: ${{ inputs.expected-digests }}' \
			'REQUIRE_EXPECTED_DIGESTS: ${{ inputs.require-expected-digests }}' \
			'REPLACE_EXISTING_ASSETS: ${{ inputs.replace-existing-assets }}' \
			'ARTIFACT_NAME: ${{ inputs.artifact-name }}' \
			"RELEASE_TAG: \${{ inputs.release-tag != '' && inputs.release-tag || github.ref_name }}"; do
			assert_line "          ${env_line}"
		done
	done
	run _upload_step "Check SBOM upload inputs"
	assert_line "        run: python3 -I .lgtm-ci-tooling/scripts/ci/actions/sbom_release_plan.py check-inputs"
}

@test "reusable-sbom-release-upload: inputs are checked before the artifact download" {
	run awk '
		/^      - name: Check SBOM upload inputs$/ { check = NR }
		/^      - name: Download SBOM artifact$/ { download = NR }
		/^      - name: Upload SBOM to GitHub Release$/ { upload = NR }
		END { exit !(check && download && upload && check < download && download < upload) }
	' "$UPLOAD_WORKFLOW"
	assert_success
}

# artifact-id selects the exact artifact; name and artifact-ids are mutually
# exclusive in download-artifact, so name is blanked when an ID is given.
@test "reusable-sbom-release-upload: artifact-id download path" {
	run _upload_step "Download SBOM artifact"
	assert_success
	assert_line "          name: \${{ inputs.artifact-id == '' && inputs.artifact-name || '' }}"
	assert_line '          artifact-ids: ${{ inputs.artifact-id }}'
	assert_line '          path: sbom-artifact'
	assert_line '          skip-decompress: true'
	refute_output --partial 'github-token'
	refute_output --partial 'run-id'
}

@test "reusable-sbom: outputs the uploaded artifact's ID and name" {
	run awk '/^      artifact-id:$/{show=1;next} show&&/^      [a-z]/ {exit} show{print}' "$WORKFLOW"
	assert_success
	assert_output --partial "value: \${{ jobs.release-assets.outputs.artifact-id || 'none' }}"
	run awk '/^      artifact-name:$/{n++} n==2{show=1} show&&/value:/{print;exit}' "$WORKFLOW"
	assert_output --partial "value: \${{ jobs.release-assets.outputs.artifact-name || 'none' }}"
	run awk '
		/^  release-assets:/ { in_job = 1 }
		/^  [a-zA-Z0-9_-]+:/ && !/^  release-assets:/ { in_job = 0 }
		in_job { print }
	' "$WORKFLOW"
	assert_line '      artifact-id: ${{ steps.upload-artifact.outputs.artifact-id }}'
	assert_line "      artifact-name: \${{ steps.upload-artifact.outcome == 'success' && inputs.artifact-name || '' }}"
	assert_line '        id: upload-artifact'
}

@test "SBOM upload: cosign verification uses pinned tooling and the original archive" {
	run _upload_step "Upload SBOM to GitHub Release"
	assert_line "          WORKFLOW_REPOSITORY: \${{ job.workflow_repository || 'lgtm-hq/lgtm-ci' }}"
	assert_line '          WORKFLOW_SHA: ${{ job.workflow_sha }}'
	assert_line '          SBOM_ARCHIVE: "true"'
	run awk '/uses: sigstore\/cosign-installer@[a-f0-9]+ / { install = NR }
		/name: Upload SBOM to GitHub Release$/ { publish = NR }
		END { exit !(install && publish && install < publish) }' "$UPLOAD_WORKFLOW"
	assert_success
}

@test "SBOM upload: default block preset includes TUF with no caller override" {
	run grep -F 'default: "sbom-upload"' "$UPLOAD_WORKFLOW"
	assert_success
	run awk '
		/^  upload-release-assets:/ { on = 1 }
		on && /allowed-endpoints: >-/ { show = 1 }
		show { print }
		show && /inputs\.allowed-endpoints\) \}\}/ { exit }
	' "$UPLOAD_WORKFLOW"
	assert_output --partial "&& (inputs.egress-preset || 'sbom-upload') || 'sbom-upload-private']"
	run grep -F 'tuf-repo-cdn.sigstore.dev:443' "$UPLOAD_WORKFLOW"
	assert_success
}

# The space-joined host list of one preset in a workflow's rendered map.
_preset_hosts() {
	awk -v key="\"$2\":\"" '
		/lgtm-ci-egress-presets:begin/ { on = 1; next }
		/lgtm-ci-egress-presets:end/ { on = 0 }
		on { map = map " " $0 }
		END {
			start = index(map, key)
			if (!start) exit 1
			rest = substr(map, start + length(key))
			print substr(rest, 1, index(rest, "\"") - 1)
		}
	' "$1"
}

@test "SBOM private presets: no public Sigstore host on producer or uploader (#1960)" {
	run _preset_hosts "$WORKFLOW" sbom-private
	assert_success
	assert_output --partial "fulcio.githubapp.com:443"
	assert_output --partial "timestamp.githubapp.com:443"
	refute_output --partial "sigstore.dev"
	run _preset_hosts "$UPLOAD_WORKFLOW" sbom-upload-private
	assert_success
	assert_output --partial "tuf-repo.github.com:443"
	refute_output --partial "sigstore.dev"
	# The keyless presets keep public Sigstore.
	run _preset_hosts "$WORKFLOW" sbom
	assert_output --partial "rekor.sigstore.dev:443"
}

@test "SBOM egress: downstream harden-runner steps pick the private preset unless keyless" {
	local workflow private default steps
	for workflow in "$WORKFLOW" "$UPLOAD_WORKFLOW"; do
		private=sbom-private default=sbom
		[[ "$workflow" == "$UPLOAD_WORKFLOW" ]] && private=sbom-upload-private default=sbom-upload
		steps="$(grep -c 'uses: step-security/harden-runner@' "$workflow")"
		# Every harden-runner but the validate job's forces the private preset.
		run grep -c "|| '${private}'\]" "$workflow"
		assert_output "$((steps - 1))"
		# Every guard checks the caller's own preset name (#1960).
		run grep -c "\[inputs.egress-preset || '${default}'\] == null" "$workflow"
		assert_output "$steps"
		run grep -F -A4 'LGTM_CI_SBOM_SIGSTORE_EGRESS: >-' "$workflow"
		assert_output --partial "inputs.verification == 'keyless-public'"
		assert_output --partial "github.event.repository.visibility == 'public'"
		assert_output --partial "format('{0}', github.event.repository.private) == 'false'"
	done
	# Report mode reaches public Sigstore only for a public attestation.
	run grep -F -A9 'LGTM_CI_SBOM_SIGSTORE_EGRESS: >-' "$WORKFLOW"
	assert_output --partial "inputs.mode != 'release-assets' && inputs.create-attestation"
	refute_output --partial "inputs.mode != 'release-assets' ||"
}

@test "SBOM egress: validate jobs harden with the private baseline, never caller overrides (#1960)" {
	local workflow private block
	for workflow in "$WORKFLOW" "$UPLOAD_WORKFLOW"; do
		private=sbom-private
		[[ "$workflow" == "$UPLOAD_WORKFLOW" ]] && private=sbom-upload-private
		block="$(awk '
			/^  validate:/ { on = 1; next }
			on && /^  [a-z-]+:$/ { exit }
			on && /uses: step-security\/harden-runner@/ { harden = 1 }
			on && harden && /allowed-endpoints:/ { print; exit }
		' "$workflow")"
		[[ "$block" == *"fromJSON(env.LGTM_CI_EGRESS_PRESETS)['${private}']"* ]]
		[[ "$block" != *"inputs."* ]]
	done
	# The uploader's job starts only after its validate job checked the list.
	run grep -F -A2 '  upload-release-assets:' "$UPLOAD_WORKFLOW"
	assert_output --partial 'needs: [validate]'
	# The producer resolves in both modes, with the inputs report mode reads.
	run awk '
		/- name: Resolve verification mode/ { on = 1; next }
		on && /^      - name: / { exit }
		on { print }
	' "$WORKFLOW"
	refute_output --partial "if: inputs.mode == 'release-assets'"
	assert_output --partial 'MODE: ${{ inputs.mode }}'
	assert_output --partial 'CREATE_ATTESTATION: ${{ inputs.create-attestation }}'
	assert_output --partial 'ALLOWED_ENDPOINTS: ${{ inputs.allowed-endpoints }}'
}

@test "SBOM verification input defaults to auto, documents public Rekor, has no none" {
	run awk '/^      verification:$/{show=1;next} show&&/^      [a-z]/ {exit} show{print}' "$WORKFLOW"
	assert_output --partial 'default: "auto"'
	assert_output --partial "PUBLIC Rekor"
	refute_output --partial "none"
	run awk '/^      verification:$/{show=1;next} show&&/^      [a-z]/ {exit} show{print}' "$UPLOAD_WORKFLOW"
	assert_output --partial 'default: "auto"'
	refute_output --partial "none"
}

@test "reusable-sbom: validate resolves the mode before release-assets signs or attests" {
	run grep -F 'verification-mode: ${{ steps.verification.outputs.verification-mode }}' "$WORKFLOW"
	assert_success
	run grep -F 'REPOSITORY_VISIBILITY: ${{ github.event.repository.visibility }}' "$WORKFLOW"
	assert_success
	run grep -cF "if: startsWith(needs.validate.outputs.verification-mode, 'keyless')" "$WORKFLOW"
	assert_output "2"
	run grep -cF "if: needs.validate.outputs.verification-mode == 'github-attestation'" "$WORKFLOW"
	assert_output "2"
	run grep -F 'expected-digests: ${{ steps.digests.outputs.expected-digests }}' "$WORKFLOW"
	assert_success
	run grep -E 'uses: actions/attest-build-provenance@[0-9a-f]{40} ' "$WORKFLOW"
	assert_success
}

@test "SBOM upload: Cosign is installed only for keyless verification" {
	run grep -F -A1 "name: Install Cosign" "$UPLOAD_WORKFLOW"
	assert_output --partial "if: startsWith(steps.check.outputs.verification-mode, 'keyless')"
}

@test "reusable-sbom: release generation requires the pinned install step's executable" {
	run awk '
		/^  release-assets:$/ { release = 1 }
		release && /^      - name:/ { install = generate = 0 }
		release && /- name: Install Syft$/ { install = 1 }
		install && /id: syft$/ { id = 1 }
		install && /STEP: install$/ { step = 1 }
		install && /run: bash .*generate-sbom-release-assets\.sh$/ && id && step { ready = 1 }
		ready && /- name: Generate multi-format SBOMs$/ { generate = 1 }
		generate && /SBOM_SYFT_BIN: \$\{\{ steps\.syft\.outputs\.syft-path \}\}$/ { found = 1 }
		END { exit !found }
	' "$WORKFLOW"
	assert_success
}

#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Exercise the Trivy installer source and each inline copy with real tar/SHA-256 fixtures.
# The inline copies are generated from scripts/ci/bootstrap/install-verified-trivy.sh by
# scripts/ci/bootstrap/sync_inline_blocks.py (#1450); both forms run here.
# Bats isolates exported test state.
# shellcheck disable=SC2030,SC2031

load "../../helpers/common"

setup() {
	require_python_yaml
	export FIXTURE="${BATS_TEST_TMPDIR}/fixture.tar.gz"
	export EVENTS="${BATS_TEST_TMPDIR}/events"
	mkdir -p "${BATS_TEST_TMPDIR}/bin" "${BATS_TEST_TMPDIR}/installers"
	"$PY" - "$PROJECT_ROOT" "$BATS_TEST_TMPDIR" <<'PY'
"""Prepare verified archive fixtures from maintained Docker workflows."""

import hashlib
import io
import re
import shlex
import sys
import tarfile
from pathlib import Path

import yaml


def create_archive(scratch: Path) -> str:
    """Build a tiny executable tar and return its real SHA-256."""
    payload = (
        b'#!/bin/sh\nset -eu\nif [ "$1" = --version ]; then\n'
        b'[ ! -s "$GITHUB_PATH" ] || exit 96\n'
        b'echo execute >> "$EVENTS"\necho "Version: $EXPECTED_VERSION"\nelse\n'
        b'[ "$1" = image ] && [ "$#" = 2 ] && [ -n "$2" ]\n'
        b'[ "${TRIVY_SKIP_VERSION_CHECK:-}" = true ]\n'
        b'[ "${TRIVY_DISABLE_TELEMETRY:-}" = true ]\n'
        b'[ -s "$GITHUB_PATH" ]\necho scan >> "$EVENTS"\nfi\n'
    )
    with tarfile.open(scratch / "fixture.tar.gz", "w:gz") as archive:
        member = tarfile.TarInfo("trivy")
        member.mode = 0o755
        member.size = len(payload)
        archive.addfile(member, io.BytesIO(payload))
    return hashlib.sha256((scratch / "fixture.tar.gz").read_bytes()).hexdigest()


def prepare_fixture() -> None:
    """Validate scanner boundaries and replace release pins only in scratch."""
    root, scratch = map(Path, sys.argv[1:])
    source = root / "scripts/ci/bootstrap/install-verified-trivy.sh"
    source_text = source.read_text()
    version = re.search(r"^version=([0-9.]+)$", source_text, re.M)[1]
    pins = re.findall(r"^    checksum=([a-f0-9]{64}) # v[0-9.]+$", source_text, re.M)
    assert len(pins) == 2
    (scratch / "version").write_text(version)
    digest = create_archive(scratch)
    installers = []
    scanners = []
    for path in sorted((root / ".github/workflows").glob("reusable-docker*.yml")):
        workflow = yaml.safe_load(path.read_text())
        inputs = workflow.get("on", workflow.get(True))["workflow_call"]["inputs"]
        assert not any("trivy" in name for name in inputs), path
        for job in workflow["jobs"].values():
            steps = job.get("steps", [])
            for index, step in enumerate(steps):
                if not step.get("uses", "").startswith("aquasecurity/trivy-action@"):
                    continue
                assert re.fullmatch(r"aquasecurity/trivy-action@[a-f0-9]{40}", step["uses"])
                install = steps[index - 1]
                assert install["name"] == "Install verified Trivy"
                assert install.get("if") == step.get("if")
                assert set(install) - {"if"} == {"name", "shell", "run"}
                assert ("if" in install) == ("if" in step)
                assert install["shell"] == "bash"
                assert step["with"]["skip-setup-trivy"] == "true"
                assert "version" not in step["with"], "verified installer owns the version"
                assert step["with"]["severity"] == "CRITICAL,HIGH"
                assert step["with"]["format"] == "sarif"
                assert step["with"]["exit-code"] == "${{ inputs.scan-exit-code }}"
                body = install["run"]
                assert ".lgtm-ci-tooling" not in body
                assert "get.trivy.dev" not in body
                installers.append(body)
                env = step.get("env", {})
                scanners.append(
                    "\n".join(f"export {key}={shlex.quote(str(value))}" for key, value in env.items())
                    + "\ntrivy image " + shlex.quote(step["with"]["image-ref"]) + "\n"
                )
    assert len(installers) == 4
    assert len(set(installers)) == 1
    # The generated copies' source script runs as a fifth boundary.
    installers.append(source_text)
    scanners.append(scanners[0])
    for index, body in enumerate(installers):
        for pin in pins:
            assert body.count(pin) == 1
            body = body.replace(pin, digest)
        (scratch / "installers" / f"{index}.bash").write_text(body)
        (scratch / "installers" / f"{index}.scan").write_text(scanners[index])


prepare_fixture()
PY
	export EXPECTED_VERSION
	EXPECTED_VERSION="$(cat "${BATS_TEST_TMPDIR}/version")"
	cat >"${BATS_TEST_TMPDIR}/bin/curl" <<'MOCK'
#!/usr/bin/env bash
set -eu
args=" $* "
for flag in --fail --silent --show-error --location --connect-timeout --max-time; do
	[[ "$args" == *" $flag "* ]] || exit 91
done
[[ "$args" == *" --proto =https "* && "$args" == *" --proto-redir =https "* ]] || exit 92
output=
while [[ $# -gt 0 ]]; do
	case "$1" in
	-o | --output) output=$2; shift 2 ;;
	*) url=$1; shift ;;
	esac
done
printf '%s\n' "$url" >>"$EVENTS"
[[ "$url" == "https://github.com/aquasecurity/trivy/releases/download/v${EXPECTED_VERSION}/trivy_${EXPECTED_VERSION}_Linux-${EXPECTED_ARCH}.tar.gz" ]] || exit 93
[[ "${FAILURE:-}" != http ]] || exit 22
if [[ "${FAILURE:-}" == checksum ]]; then printf corrupt >"$output"
else cp "$FIXTURE" "$output"; fi
MOCK
	# BSD sha256sum (macOS) lacks --strict; emulate GNU --check --strict there.
	if ! sha256sum --version 2>/dev/null | grep -q GNU; then
		cat >"${BATS_TEST_TMPDIR}/bin/sha256sum" <<'MOCK'
#!/usr/bin/env bash
set -eu
[[ "$*" == "--check --strict" ]] || exit 94
status=0
while read -r expected path; do
	actual=$(shasum -a 256 "$path" | cut -d' ' -f1)
	if [[ "$actual" == "$expected" ]]; then echo "$path: OK"
	else echo "$path: FAILED"; status=1; fi
done
exit "$status"
MOCK
	fi
	cat >"${BATS_TEST_TMPDIR}/bin/tar" <<'MOCK'
#!/usr/bin/env bash
echo extract >>"$EVENTS"
exec /usr/bin/tar "$@"
MOCK
	chmod +x "${BATS_TEST_TMPDIR}/bin/"*
	export PATH="${BATS_TEST_TMPDIR}/bin:$PATH"
}

exercise_boundaries() {
	local arch="$1" failure="${2:-}" os="${3:-Linux}" script
	for script in "${BATS_TEST_TMPDIR}/installers/"*.bash; do
		export RUNNER_TEMP="${script%.bash}-runner"
		export GITHUB_PATH="${RUNNER_TEMP}/path"
		mkdir -p "$RUNNER_TEMP"
		: >"$GITHUB_PATH"
		: >"$EVENTS"
		local archive_arch=ARM64
		if [[ "$arch" == X64 ]]; then archive_arch=64bit; fi
		run env RUNNER_OS="$os" RUNNER_ARCH="$arch" FAILURE="$failure" \
			EXPECTED_ARCH="$archive_arch" bash "$script"
		if [[ -z "$failure" && "$os" == Linux && "$arch" != ARM ]]; then
			assert_success
			assert_output --partial "Version: ${EXPECTED_VERSION}"
			[ -x "$(cat "$GITHUB_PATH")/trivy" ]
			[ "$(tail -2 "$EVENTS")" = $'extract\nexecute' ]
			run env PATH="$(cat "$GITHUB_PATH"):$PATH" \
				TRIVY_SKIP_VERSION_CHECK=false TRIVY_DISABLE_TELEMETRY=false \
				bash -e "${script%.bash}.scan"
			assert_success
			[ "$(tail -1 "$EVENTS")" = scan ]
		else
			assert_failure
			if [[ "$failure" == http ]]; then [ "$status" -eq 22 ]; fi
			if [[ "$failure" == checksum ]]; then assert_output --partial FAILED; fi
			if [[ "$os" != Linux || "$arch" == ARM ]]; then [ ! -s "$EVENTS" ]; fi
			[ ! -s "$GITHUB_PATH" ]
			[ ! -e "${RUNNER_TEMP}/lgtm-ci-trivy-${EXPECTED_VERSION}" ]
			run grep -Eq '^(extract|execute)$' "$EVENTS"
			assert_failure 1
		fi
		[ -z "$(find "$RUNNER_TEMP" -name 'trivy-download.*' -print)" ]
	done
}

@test "Trivy egress: production Docker preset has no obsolete binary or notification hosts" {
	run bash -c 'source "$1"; egress_preset_endpoints docker' test \
		"${PROJECT_ROOT}/scripts/ci/lib/egress/presets.sh"
	assert_success
	refute_output --partial get.trivy.dev
	refute_output --partial check.trivy.dev
	assert_line mirror.gcr.io:443
	assert_line release-assets.githubusercontent.com:443
	run bash "${PROJECT_ROOT}/scripts/ci/egress/sync-workflow-presets.sh" --check
	assert_success
}

@test "Trivy acquisition: the source and all four boundaries install verified ARM64 before publishing PATH" {
	exercise_boundaries ARM64
}

@test "Trivy acquisition: the source and all four boundaries install verified X64 before publishing PATH" {
	exercise_boundaries X64
}

@test "Trivy acquisition: HTTP errors fail closed at every boundary" {
	exercise_boundaries ARM64 http
	exercise_boundaries X64 http
}

@test "Trivy acquisition: checksum mismatch prevents extraction, execution and PATH publication" {
	exercise_boundaries X64 checksum
	exercise_boundaries ARM64 checksum
}

@test "Trivy acquisition: unsupported runners fail before network access" {
	exercise_boundaries ARM
	[ ! -s "$EVENTS" ]
	exercise_boundaries X64 '' Windows
	[ ! -s "$EVENTS" ]
}

# The boundaries above run scratch copies with the fixture digest. This runs the
# committed source at its own path, so kcov attributes the lines to it (#1450).
@test "Trivy acquisition: the committed source's real pins reject an archive that is not the release" {
	local arch archive_arch source="${PROJECT_ROOT}/scripts/ci/bootstrap/install-verified-trivy.sh"
	for arch in X64 ARM64; do
		export RUNNER_TEMP="${BATS_TEST_TMPDIR}/source-${arch}"
		export GITHUB_PATH="${RUNNER_TEMP}/path"
		mkdir -p "$RUNNER_TEMP"
		: >"$GITHUB_PATH"
		: >"$EVENTS"
		archive_arch=ARM64
		if [[ "$arch" == X64 ]]; then archive_arch=64bit; fi
		run env RUNNER_OS=Linux RUNNER_ARCH="$arch" EXPECTED_ARCH="$archive_arch" bash "$source"
		assert_failure
		assert_output --partial FAILED
		[ "$(cat "$EVENTS")" = "https://github.com/aquasecurity/trivy/releases/download/v${EXPECTED_VERSION}/trivy_${EXPECTED_VERSION}_Linux-${archive_arch}.tar.gz" ]
		[ ! -s "$GITHUB_PATH" ]
		[ ! -e "${RUNNER_TEMP}/lgtm-ci-trivy-${EXPECTED_VERSION}" ]
		[ -z "$(find "$RUNNER_TEMP" -name 'trivy-download.*' -print)" ]
	done
	: >"$EVENTS"
	for arch in ARM X86; do
		run env RUNNER_OS=Linux RUNNER_ARCH="$arch" bash "$source"
		assert_failure
		assert_output --partial 'Unsupported Docker Trivy runner architecture'
	done
	run env RUNNER_OS=Windows RUNNER_ARCH=X64 bash "$source"
	assert_failure
	assert_output --partial 'requires a Linux runner'
	[ ! -s "$EVENTS" ]
}

@test "Trivy acquisition: every inline copy matches the installer source (drift check)" {
	run "$PY" "${PROJECT_ROOT}/scripts/ci/bootstrap/sync_inline_blocks.py" --check
	assert_success
}

#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Pin the Docker scan policy to the caller's root file at the triggering SHA.

load "../../helpers/common"

setup() {
	export GITHUB_OUTPUT="$BATS_TEST_TMPDIR/output"
	BOOTSTRAP="$PROJECT_ROOT/scripts/ci/bootstrap"
	cd "$BATS_TEST_TMPDIR" || return 1
}

@test "Docker Trivy scans use only the caller's root policy and never ignore unfixed findings wholesale" {
	require_python_yaml
	"$PY" - "$PROJECT_ROOT" <<'PY'
from pathlib import Path
import re
import sys

import yaml

root = Path(sys.argv[1]) / ".github"
found = []
expected = [
    ("reusable-docker-build", "build"),
    ("reusable-docker-build", "scan"),
    ("reusable-docker-multiplatform-publish", "scan"),
    ("reusable-docker-multiplatform-validate", "build-per-platform"),
]
directory = "${{ steps.policy-dir.outputs.directory }}"
for path in [*root.glob("workflows/reusable-docker*.y*ml"), *root.glob("actions/**/action.y*ml")]:
    doc = yaml.safe_load(path.read_text())
    if "jobs" in doc:
        inputs = doc.get("on", doc.get(True))["workflow_call"]["inputs"]
        jobs = doc["jobs"]
    else:
        inputs = doc.get("inputs", {})
        jobs = {"composite": doc["runs"]}
    if "docker" in str(path.relative_to(root)):
        assert not {"ignore-unfixed", "scan-ignore-unfixed"}.intersection(inputs), path
    for name, job in jobs.items():
        steps = job.get("steps", [])
        for i, scan in enumerate(steps):
            if not scan.get("uses", "").startswith("aquasecurity/trivy-action@"):
                continue
            found.append((path.stem, name))
            prepare, checkout, resolve, install = steps[i-4:i]
            for step in (prepare, checkout, resolve, install):
                assert step.get("if") == scan.get("if") and not step.get("continue-on-error"), path
            assert prepare["id"] == "policy-dir" and "inline:begin prepare-trivyignore" in prepare["run"]
            assert re.fullmatch(r"actions/checkout@[a-f0-9]{40}", checkout["uses"])
            assert checkout["with"] == {
                "repository": "${{ github.repository }}",
                "ref": "${{ github.sha }}",
                "path": directory + "/caller",
                "persist-credentials": False,
                "sparse-checkout-cone-mode": False,
                "sparse-checkout": "/.trivyignore\n!/.trivyignore/\n",
            }, path
            if name == "scan":
                caller = [s for s in steps if s.get("uses", "").startswith("actions/checkout@")
                          and s["with"].get("path") != ".lgtm-ci-tooling"]
                assert caller == [checkout], path
            assert resolve["id"] == "policy" and "inline:begin resolve-trivyignore" in resolve["run"]
            assert resolve["env"] == {"IGNORE_DIR": directory}
            assert install["name"] == "Install verified Trivy"
            assert scan["with"]["trivyignores"] == "${{ steps.policy.outputs.path }}"
            assert "ignore-unfixed" not in scan["with"]
            assert "TRIVY_IGNORE_UNFIXED" not in scan.get("env", {})
assert sorted(found) == expected, found
PY
}

@test "Docker policy stops before checkout when Git would fall back to a full archive" {
	mkdir bin
	printf '%s\n' '#!/bin/sh' 'echo "git version 2.27.0"' >bin/git
	chmod +x bin/git
	run env PATH="$PWD/bin:$PATH" bash "$BOOTSTRAP/prepare-trivyignore.sh"
	assert_failure
	assert_output --partial 'Git 2.28'
	[ ! -s "$GITHUB_OUTPUT" ]
}

# Replay actions/checkout's non-cone setup before the first checkout, including
# the leading newline. A bare .trivyignore would also match nested names.
checkout_policy() {
	bash "$BOOTSTRAP/prepare-trivyignore.sh"
	IGNORE_DIR=$(sed -n 's/^directory=//p' "$GITHUB_OUTPUT")
	export IGNORE_DIR
	: >"$GITHUB_OUTPUT"
	checkout="$IGNORE_DIR/caller"
	mkdir -p source/nested source/.lgtm-ci-tooling
	touch source/other source/nested/.trivyignore source/.lgtm-ci-tooling/other
	git init -q source
	git -C source add .
	git -C source -c user.name=fixture -c user.email=fixture@example.invalid \
		-c commit.gpgsign=false commit -qm fixture
	git clone -q --no-checkout source "$checkout"
	git -C "$checkout" config core.sparseCheckout true
	printf '\n/.trivyignore\n!/.trivyignore/\n' >>"$checkout/.git/info/sparse-checkout"
	git -C "$checkout" checkout -q --force --detach HEAD
	[ ! -e "$checkout/other" ]
	[ ! -e "$checkout/nested" ]
	[ ! -e "$checkout/.lgtm-ci-tooling" ]
}

@test "Docker policy uses a fresh directory and passes the regular file, even when the build ref differs" {
	mkdir source .lgtm-ci-tooling
	printf 'caller\n' >source/.trivyignore
	printf 'build\n' >.trivyignore
	ln -s .lgtm-ci-tooling .lgtm-ci-trivy
	checkout_policy
	bash "$BOOTSTRAP/resolve-trivyignore.sh"
	[ "$(cat "$GITHUB_OUTPUT")" = "path=$checkout/.trivyignore" ]
	[ "$(cat "$checkout/.trivyignore")" = caller ]
	[ "$(cat .trivyignore)" = build ]
	[ -z "$(ls -A .lgtm-ci-tooling)" ]
}

@test "Docker policy leaves missing input empty and prevents implicit use of an unrelated build policy" {
	checkout_policy
	bash "$BOOTSTRAP/resolve-trivyignore.sh"
	[ ! -s "$GITHUB_OUTPUT" ]
	ln -s source/other .trivyignore
	bash "$BOOTSTRAP/resolve-trivyignore.sh"
	local empty
	empty=$(sed -n 's/^path=//p' "$GITHUB_OUTPUT")
	[[ $empty == "$IGNORE_DIR"/empty.* && -f $empty && ! -s $empty ]]
}

@test "Docker policy checks out no directory contents and rejects the directory entry" {
	mkdir -p source/.trivyignore/nested
	touch source/.trivyignore/nested/.trivyignore source/.trivyignore/other
	checkout_policy
	[ ! -e "$checkout/.trivyignore" ]
	run bash "$BOOTSTRAP/resolve-trivyignore.sh"
	assert_failure
	assert_output --partial 'regular file'
	[ ! -s "$GITHUB_OUTPUT" ]
}

@test "Docker policy rejects both live and dangling symlinks before the action can print their target" {
	mkdir source
	touch target
	ln -s "$BATS_TEST_TMPDIR/target" source/.trivyignore
	checkout_policy
	run bash "$BOOTSTRAP/resolve-trivyignore.sh"
	assert_failure
	assert_output --partial 'regular file'
	rm target
	run bash "$BOOTSTRAP/resolve-trivyignore.sh"
	assert_failure
	[ ! -s "$GITHUB_OUTPUT" ]
}

assert_policy_command_rejected() {
	mkdir source
	printf '%s\n' "$1" >source/.trivyignore
	checkout_policy
	run bash "$BOOTSTRAP/resolve-trivyignore.sh"
	assert_failure 1
	assert_output --partial 'Workflow commands'
	[ ! -s "$GITHUB_OUTPUT" ]
}

@test "Docker policy rejects a workflow command after a non-breaking space (U+00A0)" {
	assert_policy_command_rejected $'\xc2\xa0::warning::untrusted'
}

@test "Docker policy rejects a workflow command after an ideographic space (U+3000)" {
	assert_policy_command_rejected $'\xe3\x80\x80::warning::untrusted'
}

@test "Docker policy rejects a workflow command marker inside a printable comment" {
	assert_policy_command_rejected '# ::add-mask::CVE-2026-1234'
}

@test "Docker policy rejects workflow commands, an occupied output path and a redirected checkout" {
	assert_policy_command_rejected '::warning::untrusted'
	: >"$checkout/.trivyignore"
	ln -s "$checkout/.trivyignore" trivyignores
	run bash "$BOOTSTRAP/resolve-trivyignore.sh"
	assert_failure
	assert_output --partial 'already occupied'
	mv "$checkout" original
	ln -s "$BATS_TEST_TMPDIR/original" "$checkout"
	run bash "$BOOTSTRAP/resolve-trivyignore.sh"
	assert_failure
	assert_output --partial 'Invalid Trivy policy checkout'
	[ ! -s "$GITHUB_OUTPUT" ]
}

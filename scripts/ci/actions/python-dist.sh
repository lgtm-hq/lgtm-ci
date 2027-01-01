#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Build and upload Python packages to PyPI (STEP dispatch)
#
# Environment variables:
#   STEP: preflight | validate | build | select-dist | validate-dist |
#         extract-dist-metadata | set-published | summary
#   WORKING_DIRECTORY: Directory containing the package (default: .)
#   VERIFY_TAG_VERSION: Verify git tag matches pyproject.toml version
#   ENSURE_TAG_ON_DEFAULT_BRANCH: Verify tagged commit is on the default branch
#   DEFAULT_BRANCH: Default branch name (default: main)
#   PACKAGE_NAME: Package name (for summary)
#   PACKAGE_VERSION: Package version (for summary)
#   DRY_RUN: Whether this is a dry run
#   TEST_PYPI: Whether publishing to TestPyPI
#   PUBLISHED: Whether the package was published
#   VALIDATE_STRICT: When true, fail validate-dist if twine/uv cannot run twine check
#   SIGNER_WORKFLOW: verify-attestations signer; empty means the build reusable
#   ONLY_FILES: select-dist JSON array of {filename, sha256} objects to stage
#   SELECTED_DIST_DIR: validate-dist, verify-attestations and
#     extract-dist-metadata read this directory (default: dist)
set -euo pipefail

: "${STEP:?STEP is required}"
: "${LGTM_CI_WORKING_DIRECTORY=${WORKING_DIRECTORY:-.}}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
source "$SCRIPT_DIR/../lib/actions.sh"
# shellcheck source=../lib/annotation.sh
source "$SCRIPT_DIR/../lib/annotation.sh"
source "$SCRIPT_DIR/../lib/publish.sh"

_validate_working_directory() {
	local dir="${1:-.}"

	if [[ -z "$dir" || "$dir" == "/" || "$dir" == "~" || "$dir" == ~/* || "$dir" =~ ^~(/|$) ]]; then
		die "Refusing to use unsafe WORKING_DIRECTORY: ${dir:-<empty>}"
	fi

	if [[ -n "${HOME:-}" && ("$dir" == "$HOME" || "$dir" == "${HOME}/"*) ]]; then
		die "Refusing to use unsafe WORKING_DIRECTORY: ${dir}"
	fi

	if [[ ! -d "$dir" ]]; then
		die "WORKING_DIRECTORY does not exist: ${dir}"
	fi
}

# Signer of every attestation reusable-build-python-dist.yml creates: a
# reusable's certificate names the reusable's own workflow, never the caller's
# (#1226). The caller stays bound through `--repo`.
PYPI_BUILD_SIGNER_WORKFLOW="lgtm-hq/lgtm-ci/.github/workflows/reusable-build-python-dist.yml"

# The whole accepted --signer-workflow shape, anchored at both ends:
#   host/      optional, with a dot, and no scheme (gh adds https:// itself and
#              treats a dotted first component as the host)
#   owner/     starts with a letter or digit, so never a flag such as --x
#   repo/      letters, digits, ".", "_" and "-"
#   .github/workflows/<file>.yml|.yaml  one filename: Actions loads workflows
#              only from that directory itself, so no nested path
#   @ref       optional pin: refs/... or a full 40- or 64-digit object ID; gh
#              then requires that exact ref (cli/cli v2.107.0 policy.go)
# No component admits whitespace or control characters.
SIGNER_HOST_LABEL='[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?'
SIGNER_WORKFLOW_PATTERN="^(${SIGNER_HOST_LABEL}(\.${SIGNER_HOST_LABEL})+/)?[A-Za-z0-9][A-Za-z0-9-]*/([A-Za-z0-9._-]+)/\.github/workflows/([^/[:space:][:cntrl:]]+\.ya?ml)(@(refs/[[:graph:]]+|[0-9a-fA-F]{40}|[0-9a-fA-F]{64}))?$"

# Print the `gh attestation verify --signer-workflow` value for the
# signer-workflow input $1 of the calling repository $2. Empty or blank (the
# input omitted or set to "") is the build reusable. A path inside the caller,
# `.github/workflows/<file>`, is qualified with the caller first; the result
# must then match SIGNER_WORKFLOW_PATTERN, or nothing reaches gh.
_resolve_signer_workflow() {
	local signer="$1"
	local repository="$2"
	local repo=""
	local ref=""

	signer="${signer#"${signer%%[![:space:]]*}"}"
	signer="${signer%"${signer##*[![:space:]]}"}"
	if [[ -z "$signer" ]]; then
		printf '%s\n' "$PYPI_BUILD_SIGNER_WORKFLOW"
		return 0
	fi
	if [[ "$signer" == .github/workflows/* || "$signer" == /.github/workflows/* ]]; then
		signer="${repository}/${signer#/}"
	fi
	if [[ ! "$signer" =~ $SIGNER_WORKFLOW_PATTERN ]]; then
		log_error "signer-workflow '${signer}' must be .github/workflows/<file> or" \
			"[host/]owner/repo/.github/workflows/<file>, optionally @refs/... or @<full commit SHA>"
		return 1
	fi
	repo="${BASH_REMATCH[5]:-}"
	ref="${BASH_REMATCH[8]:-}"
	if [[ "$repo" == "." || "$repo" == ".." ]] ||
		{ [[ "$ref" == refs/* ]] && ! git check-ref-format "$ref" >/dev/null 2>&1; }; then
		log_error "signer-workflow '${signer}' must be .github/workflows/<file> or" \
			"[host/]owner/repo/.github/workflows/<file>, optionally @refs/... or @<full commit SHA>"
		return 1
	fi
	printf '%s\n' "$signer"
}

# Print the ONLY_FILES entries of $1 as sha256<TAB>filename lines; fail unless
# it is one non-empty array of {filename, sha256} with no filename twice. \z,
# not $: jq's $ also matches before a trailing newline. "!" is the PEP 440
# epoch (1!2.3.4), which the recovery planner lists too.
_selected_dist_entries() {
	jq -ers 'if length == 1 and (.[0] | type == "array" and length > 0 and all(.[];
			type == "object"
			and (.filename | type == "string"
				and test("\\A[A-Za-z0-9][A-Za-z0-9._+!-]*[.](whl|tar[.]gz|zip)\\z"))
			and (.sha256 | type == "string" and test("\\A[0-9a-fA-F]{64}\\z")))
			and (map(.filename) | length == (unique | length)))
		then .[0][] | [(.sha256 | ascii_downcase), .filename] | @tsv
		else error("invalid") end' <<<"$1" 2>/dev/null
}

_validate_working_directory "$LGTM_CI_WORKING_DIRECTORY"
cd "$LGTM_CI_WORKING_DIRECTORY"
DIST_DIR="${LGTM_CI_SELECTED_DIST_DIR=${SELECTED_DIST_DIR:-dist}}"

# Prefix a path relative to the current working directory with OUTPUT_PREFIX
# (the caller's working-directory input, which the step already cd'ed into)
# so outputs resolve from the workspace root. "." and empty leave the path
# unchanged. Deliberately not WORKING_DIRECTORY: the build step reads that
# as a directory to enter and validates it against the current directory.
_workspace_relative() {
	local rel="$1"
	local wd="${OUTPUT_PREFIX:-.}"
	wd="${wd%/}"
	if [[ -z "$wd" || "$wd" == "." ]]; then
		printf '%s\n' "$rel"
	else
		printf '%s/%s\n' "$wd" "$rel"
	fi
}

case "$STEP" in
preflight)
	: "${VERIFY_TAG_VERSION:=false}"
	: "${ENSURE_TAG_ON_DEFAULT_BRANCH:=false}"
	: "${DEFAULT_BRANCH:=main}"

	if [[ "$VERIFY_TAG_VERSION" != "true" && "$ENSURE_TAG_ON_DEFAULT_BRANCH" != "true" ]]; then
		log_info "Preflight checks disabled, skipping"
		exit 0
	fi

	tag="${GITHUB_REF_NAME:-}"
	if [[ -z "$tag" ]]; then
		die "GITHUB_REF_NAME not set; cannot run tag preflight"
	fi

	if [[ "$VERIFY_TAG_VERSION" == "true" ]]; then
		version=$(extract_pypi_version ".") || die "Could not extract version from pyproject.toml"
		tag_stripped="${tag#v}"
		log_info "pyproject version: ${version} / tag: ${tag} (stripped: ${tag_stripped})"
		if [[ "$version" != "$tag_stripped" ]]; then
			die "Version mismatch: pyproject=${version} tag=${tag}"
		fi
		log_success "Tag version matches pyproject.toml"
	fi

	if [[ "$ENSURE_TAG_ON_DEFAULT_BRANCH" == "true" ]]; then
		# DEFAULT_BRANCH goes into a refspec below; reject globs, colons,
		# @{upstream}-style shorthands and other non-branch names before
		# building anything from it (full-ref form, not --branch, so the
		# local-only shorthands are refused too).
		if ! git check-ref-format "refs/heads/${DEFAULT_BRANCH}" >/dev/null 2>&1; then
			die "Invalid default-branch: ${DEFAULT_BRANCH}"
		fi
		default_ref="refs/remotes/origin/${DEFAULT_BRANCH}"
		if ! git show-ref --verify --quiet "$default_ref"; then
			# The reusable workflow checks out full history, so the ref exists
			# and no network call happens there (#1031). The direct composite
			# is documented for an ordinary shallow checkout, which has no
			# origin/<default> ref: fetch only that branch through the remote
			# actions/checkout configured. No --depth: in a shallow repository
			# a plain single-ref fetch stops at commits already present (the
			# tagged commit), so for an on-branch tag it pulls only tag..tip
			# and the ancestry check has what it needs; an off-branch tag pulls
			# the branch's full history and still fails the check correctly. A
			# --depth=1 fetch would hide the tag commit whenever the default
			# branch has advanced past it and fail the check for a tag that is
			# on the branch. GIT_TERMINAL_PROMPT=0 makes a missing credential
			# fail instead of waiting on a terminal prompt (askpass helpers and
			# SSH agents on self-hosted runners are left as configured).
			log_info "Default branch ref ${default_ref} is missing (shallow checkout); fetching refs/heads/${DEFAULT_BRANCH} from origin"
			if ! GIT_TERMINAL_PROMPT=0 git fetch --no-tags origin \
				"+refs/heads/${DEFAULT_BRANCH}:${default_ref}"; then
				die "Could not fetch refs/heads/${DEFAULT_BRANCH} from origin for the tag-on-default-branch check (the checkout has no ${default_ref}). If ${DEFAULT_BRANCH} is not the repository default branch, set default-branch. Otherwise the remote rejected the fetch, typically a private repository on a shallow actions/checkout with persist-credentials: false: use fetch-depth: 0 (full history, no fetch needed) or persist-credentials: true (this step then fetches with the checkout's credentials)."
			fi
		fi
		ref="${GITHUB_REF:-refs/tags/${tag}}"
		tag_commit=$(git rev-parse "${ref}^{}")
		log_info "Tag ${tag} -> ${tag_commit}"
		if git merge-base --is-ancestor "$tag_commit" "$default_ref"; then
			log_success "Tag commit is on ${DEFAULT_BRANCH}"
		else
			die "Tag commit is not on ${DEFAULT_BRANCH}; aborting publish"
		fi
	fi
	;;

validate)
	log_info "Validating package metadata..."

	if [[ ! -f "pyproject.toml" ]]; then
		die "pyproject.toml not found in $LGTM_CI_WORKING_DIRECTORY"
	fi

	# Extract and validate version
	version=$(extract_pypi_version ".") || die "Could not extract version from pyproject.toml"
	# Python dists are PEP 440 by definition (1.2.3a1, not 1.2.3-alpha.1); the
	# SemVer validator stays for the non-Python callers.
	if ! validate_pep440_version_format "$version"; then
		die "Invalid version format: $version (expected canonical PEP 440)"
	fi

	# Extract name
	name=$(extract_pypi_name ".") || true
	if [[ -z "$name" ]]; then
		die "Could not extract package name from pyproject.toml"
	fi

	log_success "Package metadata valid: $name@$version"
	;;

build)
	log_info "Building Python package..."

	abs_pwd=$(pwd -P)
	if [[ "$abs_pwd" == "/" ]]; then
		die "Refusing to run build from filesystem root"
	fi

	repo_root=""
	if [[ -n "${GITHUB_WORKSPACE:-}" ]]; then
		repo_root=$(cd "$GITHUB_WORKSPACE" && pwd -P)
	elif git rev-parse --show-toplevel >/dev/null 2>&1; then
		repo_root=$(cd "$(git rev-parse --show-toplevel)" && pwd -P)
	fi
	if [[ -z "$repo_root" ]]; then
		die "Cannot determine repository root; refusing build cleanup"
	fi
	case "$abs_pwd" in
	"$repo_root" | "$repo_root"/*) ;;
	*)
		die "Refusing to build outside repository root: $abs_pwd (root: $repo_root)"
		;;
	esac

	# Clean previous builds (paths relative to WORKING_DIRECTORY after cd above)
	rm -rf dist/ build/
	shopt -s nullglob
	rm -rf ./*.egg-info/
	shopt -u nullglob

	# Extract version and name
	version=$(extract_pypi_version ".") || die "Could not extract version"
	name=$(extract_pypi_name ".") || die "Could not extract package name from pyproject.toml"
	if [[ -z "$name" ]]; then
		die "Could not extract package name from pyproject.toml"
	fi

	# Build using uv or python -m build
	if command -v uv >/dev/null 2>&1; then
		log_info "Running uv build..."
		uv build
	elif command -v python >/dev/null 2>&1; then
		log_info "uv not found, falling back to python -m build..."
		python -m build
	else
		die "Neither uv nor python found. Please install uv or python with build module."
	fi

	# Verify build output
	if [[ ! -d "dist" ]]; then
		die "Build failed: dist/ directory not created"
	fi

	wheel_count=$(find dist -name "*.whl" 2>/dev/null | wc -l)
	sdist_count=$(find dist -name "*.tar.gz" 2>/dev/null | wc -l)

	if ((wheel_count == 0 && sdist_count == 0)); then
		die "Build failed: no distribution files created"
	fi

	log_success "Build complete: $wheel_count wheel(s), $sdist_count sdist(s)"

	# List built files
	log_info "Built files:"
	ls -la dist/

	set_github_output "version" "$version"
	set_github_output "name" "$name"
	;;

select-dist)
	# Release recovery uploads the files PyPI lacks and nothing else (#1938).
	# They are copied into a new directory, so dist/ keeps every file and
	# nothing already in the workspace can join the upload. The digest is
	# checked on the copy, the bytes that are uploaded. dist-dir is set last:
	# any failure above it selects nothing.
	if [[ -L "dist" || ! -d "dist" ]]; then
		die "dist/ directory not found"
	fi
	entries="$(_selected_dist_entries "${ONLY_FILES:-}")" ||
		die "ONLY_FILES must be a non-empty JSON array of {filename, sha256} objects, each distribution filename once"
	staged_dir="$(mktemp -d ".lgtm-ci-selected-dist.XXXXXX")" || die "cannot create the staging directory"
	# The upload action's container may run as another user.
	chmod 755 "$staged_dir"
	count=0
	while IFS=$'\t' read -r expected name; do
		if [[ -L "dist/${name}" ]]; then
			die "'${name}' is a symbolic link; refusing to upload it"
		fi
		[[ -f "dist/${name}" ]] || die "the artifact has no regular file '${name}'"
		# -P copies a link swapped in since the check as a link, caught below.
		cp -P "dist/${name}" "${staged_dir}/${name}" || die "cannot stage '${name}'"
		if [[ -L "${staged_dir}/${name}" || ! -f "${staged_dir}/${name}" ]]; then
			die "the staged '${name}' is not a regular file"
		fi
		actual="$(file_sha256 "${staged_dir}/${name}")" || die "cannot hash '${name}'"
		if [[ "$actual" != "$expected" ]]; then
			die "sha256 mismatch for '${name}': planned ${expected}, artifact ${actual}"
		fi
		count=$((count + 1))
	done <<<"$entries"
	log_success "Staged ${count} file(s) with the planned digests in ${staged_dir}/"
	set_github_output "dist-dir" "$staged_dir"
	;;

validate-dist)
	log_info "Validating distribution files..."

	if [[ ! -d "$DIST_DIR" ]]; then
		die "${DIST_DIR}/ directory not found"
	fi

	# validate_pypi_package runs twine when available, or provisions it via
	# `uv run --with twine twine check` (no `uv pip install --system` — PEP 668).
	if validate_pypi_package "$DIST_DIR"; then
		log_success "Distribution validation passed"
	else
		die "Distribution validation failed"
	fi
	;;

write-checksums)
	# SHA256SUMS next to the distributions, so the GitHub Release can attach a
	# manifest and a verifier can `sha256sum --check` (release-security
	# policy, section 1). Written after the attestation step so the manifest
	# is not itself an attestation subject. Only distribution files are
	# listed; the manifest never lists itself.
	if [[ ! -d "dist" ]]; then
		die "dist/ directory not found"
	fi
	mapfile -t dist_files < <(find dist -maxdepth 1 -type f \( -name '*.whl' -o -name '*.tar.gz' -o -name '*.zip' \) -exec basename {} \; | sort)
	if ((${#dist_files[@]} == 0)); then
		die "No distribution files in dist/ to checksum"
	fi
	if command -v sha256sum >/dev/null 2>&1; then
		(cd dist && sha256sum "${dist_files[@]}") >dist/SHA256SUMS
	else
		(cd dist && shasum -a 256 "${dist_files[@]}") >dist/SHA256SUMS
	fi
	log_success "Wrote dist/SHA256SUMS for ${#dist_files[@]} file(s)"
	# Workspace-relative, so a caller resolving the output from the
	# workspace root finds it under a non-default working directory too.
	set_github_output "checksums-path" "$(_workspace_relative "dist/SHA256SUMS")"
	;;

stage-sidecars)
	# The python-dist artifact carries dist/ plus sidecar files that must not
	# reach twine (`twine check` and `twine upload` reject a non-distribution
	# file in packages-dir). Move them beside dist/ and expose their paths.
	# Staged into a dedicated directory owned by this step, so a caller's
	# own SHA256SUMS (or a directory of that name) is never overwritten.
	checksums_path=""
	if [[ -f "dist/SHA256SUMS" ]]; then
		# mkdir -p, never rm -rf: a second call in the same job must not wipe
		# what an earlier call staged; only this manifest is replaced.
		mkdir -p ".lgtm-ci-sidecars"
		mv -f "dist/SHA256SUMS" ".lgtm-ci-sidecars/SHA256SUMS"
		checksums_path="$(_workspace_relative ".lgtm-ci-sidecars/SHA256SUMS")"
		log_info "Staged dist/SHA256SUMS -> ${checksums_path} (kept out of packages-dir)"
	fi
	set_github_output "checksums-path" "$checksums_path"
	;;

verify-attestations)
	# Every distribution file must carry a valid GitHub build-provenance
	# attestation for this repository, signed by the build reusable or the
	# signer-workflow override, before the caller's upload step runs
	# (release-security policy, section 2). Fails closed: a missing gh, a
	# missing attestation or a signer mismatch all stop the job.
	: "${GITHUB_REPOSITORY:?GITHUB_REPOSITORY is required}"
	if [[ ! -d "$DIST_DIR" ]]; then
		die "${DIST_DIR}/ directory not found"
	fi
	if ! command -v gh >/dev/null 2>&1; then
		die "gh is required to verify attestations"
	fi
	mapfile -t dist_files < <(find "$DIST_DIR" -maxdepth 1 -type f \( -name '*.whl' -o -name '*.tar.gz' -o -name '*.zip' \) | sort)
	if ((${#dist_files[@]} == 0)); then
		die "No distribution files in ${DIST_DIR}/ to verify"
	fi
	signer_workflow="$(_resolve_signer_workflow "${SIGNER_WORKFLOW:-}" "$GITHUB_REPOSITORY")" || exit 1
	# --repo binds the attestation to the caller (its source repository);
	# --signer-workflow binds the workflow that signed it. Never --signer-repo:
	# it would accept any workflow of the signer repository.
	verify_args=(--repo "$GITHUB_REPOSITORY" --signer-workflow "$signer_workflow")
	log_info "Verifying attestations for ${GITHUB_REPOSITORY} signed by ${signer_workflow}"
	failed=0
	for dist_file in "${dist_files[@]}"; do
		if with_request_errors "$SCRIPT_DIR/../lib/github/run-gh" attestation verify "$dist_file" "${verify_args[@]}"; then
			log_success "Attestation verified: $dist_file"
		else
			log_error "No valid attestation for $dist_file (repo ${GITHUB_REPOSITORY}, signer ${signer_workflow})"
			failed=$((failed + 1))
		fi
	done
	if ((failed > 0)); then
		die "$failed of ${#dist_files[@]} distribution file(s) lack a valid attestation; nothing may be uploaded"
	fi
	log_success "All ${#dist_files[@]} distribution file(s) carry a valid attestation"
	set_github_output "attestations-verified" "${#dist_files[@]}"
	;;

set-published)
	set_github_output "published" "true"
	;;

extract-dist-metadata)
	name=""
	version=""

	if [[ -f "pyproject.toml" ]]; then
		version=$(extract_pypi_version ".") || true
		name=$(extract_pypi_name ".") || true
	fi

	if [[ (-z "$name" || -z "$version") && -d "$DIST_DIR" ]]; then
		wheel_file=$(find "$DIST_DIR" -name "*.whl" -print -quit 2>/dev/null || true)
		if [[ -n "$wheel_file" ]]; then
			wheel_basename=$(basename "$wheel_file")
			wheel_name="${wheel_basename%%-*}"
			wheel_remainder="${wheel_basename#*-}"
			wheel_version="${wheel_remainder%%-*}"
			name="${name:-${wheel_name//_/-}}"
			version="${version:-$wheel_version}"
		else
			sdist_file=$(find "$DIST_DIR" \( -name "*.tar.gz" -o -name "*.zip" \) -print -quit 2>/dev/null || true)
			if [[ -n "$sdist_file" ]]; then
				sdist_basename=$(basename "$sdist_file")
				sdist_basename="${sdist_basename%.tar.gz}"
				sdist_basename="${sdist_basename%.zip}"
				sdist_version="${sdist_basename##*-}"
				sdist_name="${sdist_basename%-*}"
				name="${name:-${sdist_name//_/-}}"
				version="${version:-$sdist_version}"
			fi
		fi
	fi

	set_github_output "name" "${name:-unknown}"
	set_github_output "version" "${version:-unknown}"
	;;

summary)
	: "${PACKAGE_NAME:=unknown}"
	: "${PACKAGE_VERSION:=unknown}"
	: "${DRY_RUN:=false}"
	: "${TEST_PYPI:=false}"
	: "${PUBLISHED:=false}"

	add_github_summary "## PyPI Publishing"
	add_github_summary ""
	add_github_summary "| Property | Value |"
	add_github_summary "| -------- | ----- |"
	add_github_summary "| Package | $PACKAGE_NAME |"
	add_github_summary "| Version | $PACKAGE_VERSION |"

	if [[ "$TEST_PYPI" == "true" ]]; then
		add_github_summary "| Registry | TestPyPI |"
	else
		add_github_summary "| Registry | PyPI |"
	fi

	if [[ "$DRY_RUN" == "true" ]]; then
		add_github_summary "| Status | :construction: Dry Run (not published) |"
	elif [[ "$PUBLISHED" == "true" ]]; then
		add_github_summary "| Status | :white_check_mark: Published |"
		if [[ "$TEST_PYPI" == "true" ]]; then
			add_github_summary "| URL | https://test.pypi.org/project/$PACKAGE_NAME/$PACKAGE_VERSION/ |"
		else
			add_github_summary "| URL | https://pypi.org/project/$PACKAGE_NAME/$PACKAGE_VERSION/ |"
		fi
	else
		add_github_summary "| Status | :x: Not Published |"
	fi

	# List distribution files if they exist
	if [[ -d "dist" ]]; then
		add_github_summary ""
		add_github_summary "### Distribution Files"
		add_github_summary ""
		add_github_summary '```'
		while IFS= read -r line; do
			add_github_summary "$line"
		done < <(find dist/ -type f -ls)
		add_github_summary '```'
	fi
	;;

*)
	die_unknown_step "$STEP"
	;;
esac

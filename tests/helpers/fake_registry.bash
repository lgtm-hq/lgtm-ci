#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# A stand-in for docker and a registry that keeps its tags (#2192).

# Sets up $REG (one file for each tag, with its digest) and $CALLS (every call of the
# registry). What can go wrong:
#   WRONG=<n>, SAYS=<text>   the first n calls fail with that text
#   WRITES="<word>..."       what the first, second, ... join does: ok, unread (a source is
#                            not found, before anything is written), lost (nothing is
#                            written), partly (only the first tag) or done (everything);
#                            the last three fail with SAYS
#   AFTER_WRITE=<command>    runs after a join, as somebody else
install_fake_registry() {
	export REG="$BATS_TEST_TMPDIR/registry" CALLS="$BATS_TEST_TMPDIR/calls" WRONG=0 WRITES="" AFTER_WRITE=""
	export SAYS="${SAYS:-ERROR: unexpected status from PUT request to https://r.example/v2/x: 502 Bad Gateway}"
	export CHILD="sha256:0000000000000000000000000000000000000000000000000000000000000007"
	mkdir -p "$REG" "$BATS_TEST_TMPDIR/bin"
	: >"$CALLS"
	cat >"$BATS_TEST_TMPDIR/bin/docker" <<'EOF'
#!/usr/bin/env bash
case "$*" in
pull* | *imagetools*) ;;
*) exec docker-local "$@" ;;
esac
echo "$*" >>"$CALLS"
if (($(wc -l <"$CALLS") <= WRONG)); then
	printf '%s\n' "$SAYS" >&2
	exit 1
fi
tag_file() { printf '%s/%s' "$REG" "$(tr '/:' '__' <<<"$1")"; }
sha() { if command -v sha256sum >/dev/null; then sha256sum; else shasum -a 256; fi | cut -d' ' -f1; }
case "$*" in
*"inspect --raw "*) printf '{"manifests":[{"digest":"%s","platform":{"os":"linux","architecture":"amd64"}}]}\n' "$CHILD" ;;
*"inspect "*"@"*) ;;
*"inspect "*)
	cat "$(tag_file "$4")" 2>/dev/null || { echo "ERROR: $4: not found" >&2; exit 1; }
	;;
*"create --dry-run "*)
	shift 4
	echo "${PLAN:-index of $*}"
	;;
*"create --progress plain --metadata-file "*)
	receipt="$7" tags=()
	shift 7
	while [[ "$1" == --tag ]]; do tags+=("$2"); shift 2; done
	digest="sha256:$(printf 'index of %s' "$*" | sha)"
	read -ra writes <<<"$WRITES"
	how="${writes[$(grep -c -e '--metadata-file' "$CALLS") - 1]:-ok}"
	if [[ "$how" == unread ]]; then
		echo "ERROR: ${*: -1}: not found" >&2
		exit 1
	fi
	echo "#1 [internal] pushing ${tags[0]%:*}" >&2
	[[ "$how" != lost ]] || tags=()
	[[ "$how" != partly ]] || tags=("${tags[0]}")
	for tag in ${tags[@]+"${tags[@]}"}; do echo "$digest" >"$(tag_file "$tag")"; done
	bash -c "$AFTER_WRITE"
	if [[ "$how" != ok ]]; then
		printf '%s\n' "$SAYS" >&2
		exit 1
	fi
	printf '{"containerimage.descriptor":{"digest":"%s"}}\n' "${RECEIPT:-$digest}" >"$receipt"
	;;
esac
EOF
	chmod +x "$BATS_TEST_TMPDIR/bin/docker"
	export PATH="$BATS_TEST_TMPDIR/bin:$PATH"
}

# Lay artifacts out as actions/download-artifact v8.0.2 does for a `pattern`
# (src/download-artifact.ts at 9000827c): a single match goes directly into the folder,
# several go into folders with their names. Usage: lay_out FOLDER NAME=TEXT...
lay_out() {
	local folder="$1" one name
	rm -rf "$folder"
	mkdir -p "$folder"
	shift
	for one in "$@"; do
		name="${one%%=*}"
		if (($# == 1)); then name=.; fi
		mkdir -p "$folder/$name"
		printf '%s\n' "${one#*=}" >"$folder/$name/digest.txt"
	done
}

# Put an image behind a tag, and read what is there.
set_tag() { echo "$2" >"$REG/$(tr '/:' '__' <<<"$1")"; }
get_tag() { cat "$REG/$(tr '/:' '__' <<<"$1")"; }
writes() { grep -c -e '--metadata-file' "$CALLS" || true; }

# SPDX-License-Identifier: MIT
"""What each egress preset in ``scripts/ci/egress/presets.yml`` allows (#2278).

Pins the hosts individual presets must and must not carry, the results
storage shards, the hook-approved hosts, and the guard against wildcards and
unpinned hosts on domains anyone can register (#1495, #1644). The AI review
provider hosts come from ``scripts/ci/lib/ai_review_matrix.sh``.
"""

from __future__ import annotations

import re
import subprocess

import pytest
from assertpy import assert_that
from egress_preset_support import PRESETS_YML, ROOT, egress_presets, input_default

PRESETS = egress_presets.load(PRESETS_YML)
NAMES = PRESETS.names()
MATRIX = ROOT / "scripts" / "ci" / "lib" / "ai_review_matrix.sh"
STORAGE_PRESETS = ["github-results", "npm-publish", "release-recover"]
DOCKER_HUB_PRESETS = ("docker", "quality", "rust-release")
DOCKER_BLOB = "docker-images-prod.s3.dualstack.us-east-1.amazonaws.com:443"
ATTESTATION_STORE = "tmaproduction.blob.core.windows.net:443"

# Domains under which anyone can register a name (a storage account, bucket,
# registry, app or site). A `*` entry that could match a host under one of
# them admits hosts an attacker can create, so no preset may carry one
# (#1495). amazonaws.com and core.windows.net are listed whole (#1644); the
# narrower names below them stay listed as the ones presets are known to reach.
PUBLIC_REGISTRATION_DOMAINS = (
    "core.windows.net",
    "blob.core.windows.net",
    "web.core.windows.net",
    "azurewebsites.net",
    "azureedge.net",
    "cloudfront.net",
    "amazonaws.com",
    "s3.amazonaws.com",
    "s3.us-east-1.amazonaws.com",
    "s3.dualstack.us-east-1.amazonaws.com",
    "s3-accelerate.amazonaws.com",
    "storage.googleapis.com",
    "herokuapp.com",
    "github.io",
    "pages.dev",
    "workers.dev",
    "vercel.app",
    "netlify.app",
)

# The exact hosts on a public-registration domain that presets may list, each
# with its evidence of ownership in presets.yml (#1644). GitHub's results
# storage shards are added from expected_results_storage_hosts, not copied.
PINNED_PUBLIC_REGISTRATION_HOSTS = (
    DOCKER_BLOB,  # Docker Hub's layer bucket (#1269, #1644)
    ATTESTATION_STORE,  # GitHub's attestation store (#1824)
    "storage.googleapis.com:443",  # Chrome for Testing, path-style (accepted risk)
)


def expected_results_storage_hosts() -> list[str]:
    """Return GitHub's Actions results storage shards.

    As published in ``GET https://api.github.com/meta`` ``.domains.actions``
    (checked 2026-11-12). Deliberately a second copy of the ranges in
    presets.yml: a change there must be made here too.
    """
    shards = [*range(0, 20), *range(30, 50), *range(100, 200)]
    return [f"productionresultssa{n}.blob.core.windows.net:443" for n in shards]


def pinned_public_registration_hosts() -> set[str]:
    """Return every pinned exact host, the results storage shards included."""
    return {*PINNED_PUBLIC_REGISTRATION_HOSTS, *expected_results_storage_hosts()}


def host_under(host: str, domain: str) -> bool:
    """Return whether ``host`` is ``domain`` or a name under it."""
    return host == domain or host.endswith(f".{domain}")


def public_registration_wildcards(entries: list[str]) -> list[str]:
    """Return every wildcard entry that could match a public-registration host.

    A ``*`` matches any run of characters, so an entry matches every host
    ending with its fixed part after the last ``*``. It is flagged when that
    suffix is a name under a listed domain, or a listed domain ends with it.
    """
    flagged = []
    for entry in entries:
        if "*" not in entry:
            continue
        suffix = entry.rsplit(":", 1)[0].rsplit("*", 1)[1]
        if any(
            host_under(suffix.removeprefix("."), domain) or domain.endswith(suffix)
            for domain in PUBLIC_REGISTRATION_DOMAINS
        ):
            flagged.append(entry)
    return flagged


def unpinned_public_registration_hosts(entries: list[str]) -> list[str]:
    """Return every exact entry on a public-registration domain that is not pinned."""
    pinned = pinned_public_registration_hosts()
    return [
        entry
        for entry in entries
        if entry
        and "*" not in entry
        and entry not in pinned
        and any(
            host_under(entry.rsplit(":", 1)[0], domain)
            for domain in PUBLIC_REGISTRATION_DOMAINS
        )
    ]


def hosts(name: str) -> list[str]:
    """Return one preset's effective hosts."""
    return list(PRESETS.hosts(name))


@pytest.mark.parametrize(
    ("name", "wanted"),
    [
        ("github-minimal", ["github.com:443", "api.github.com:443"]),
        ("github-minimal", ["codeload.github.com:443"]),
        ("github-minimal", ["pipelines.actions.githubusercontent.com:443"]),
        (
            "github-tooling",
            ["codeload.github.com:443", "raw.githubusercontent.com:443"],
        ),
        ("github-tooling", ["uploads.github.com:443"]),
        ("github-tooling", ["release-assets.githubusercontent.com:443"]),
        ("github-pages", ["pipelines.actions.githubusercontent.com:443"]),
        ("github-pages", ["release-assets.githubusercontent.com:443"]),
        ("quality", ["ghcr.io:443", "docker.io:443", "semgrep.dev:443"]),
        (
            "quality",
            ["api.deps.dev:443", "pipelines.actions.githubusercontent.com:443"],
        ),
        (
            "sbom",
            ["anchore.io:443", "fulcio.sigstore.dev:443", "rekor.sigstore.dev:443"],
        ),
        ("sbom", ["oauth2.sigstore.dev:443", "uploads.github.com:443"]),
        ("sbom", ["tuf-repo-cdn.sigstore.dev:443"]),
        ("docker", ["ghcr.io:443", "docker.io:443"]),
        ("docker", ["pipelines.actions.githubusercontent.com:443"]),
        ("playwright", ["cdn.playwright.dev:443", "registry.npmjs.org:443"]),
        ("playwright", ["release-assets.githubusercontent.com:443"]),
        ("playwright", ["azure.archive.ubuntu.com:80", "archive.ubuntu.com:80"]),
        ("playwright", ["security.ubuntu.com:80", "archive.ubuntu.com:443"]),
        ("playwright", ["security.ubuntu.com:443", "storage.googleapis.com:443"]),
        ("pypi", ["pypi.org:443", "files.pythonhosted.org:443"]),
        ("pypi", ["pipelines.actions.githubusercontent.com:443"]),
        (
            "pypi",
            ["releases.astral.sh:443", "release-assets.githubusercontent.com:443"],
        ),
        ("rubygems", ["pipelines.actions.githubusercontent.com:443"]),
        ("rubygems", ["release-assets.githubusercontent.com:443"]),
        ("rubygems", ["rubygems.org:443", "api.rubygems.org:443"]),
        ("npm-publish", ["release-assets.githubusercontent.com:443"]),
        ("npm-publish", ["token.actions.githubusercontent.com:443"]),
        ("npm-publish", ["raw.githubusercontent.com:443", "registry.npmjs.org:443"]),
        ("npm-publish", ["fulcio.sigstore.dev:443", "oauth2.sigstore.dev:443"]),
        ("npm-publish", [ATTESTATION_STORE]),
        ("npm-publish", ["pipelines.actions.githubusercontent.com:443"]),
        ("scorecard", ["api.scorecard.dev:443", "api.securityscorecards.dev:443"]),
        ("scorecard", ["gcr.io:443", "pipelines.actions.githubusercontent.com:443"]),
        ("ai-review", ["pypi.org:443", "files.pythonhosted.org:443"]),
        ("ai-review", ["astral.sh:443", "releases.astral.sh:443"]),
        ("ai-review", ["raw.githubusercontent.com:443", "api.github.com:443"]),
        ("osv-scanner", ["release-assets.githubusercontent.com:443"]),
        ("osv-scanner", ["api.osv.dev:443", "api.deps.dev:443"]),
        ("osv-scanner", ["codeload.github.com:443"]),
        ("rust-release", ["crates.io:443", "release-assets.githubusercontent.com:443"]),
        ("rust-release", ["docker.io:443", "fulcio.sigstore.dev:443"]),
        ("rust-release", ["rekor.sigstore.dev:443", "tuf-repo-cdn.sigstore.dev:443"]),
        ("rust-release", ["aka.ms:443", "download.visualstudio.microsoft.com:443"]),
        ("rust-release", ["archive.ubuntu.com:80", "azure.archive.ubuntu.com:80"]),
        ("rust-release", ["security.ubuntu.com:80", "archive.ubuntu.com:443"]),
        ("rust-release", ["security.ubuntu.com:443"]),
        ("python-dist", ["files.pythonhosted.org:443", "upload.pypi.org:443"]),
        ("python-dist", ["fulcio.sigstore.dev:443", "oauth2.sigstore.dev:443"]),
        ("python-dist", ["tuf-repo-cdn.sigstore.dev:443", "releases.astral.sh:443"]),
        ("python-dist", ["release-assets.githubusercontent.com:443"]),
        ("python-dist", ["token.actions.githubusercontent.com:443"]),
        ("build-artifact", ["bun.sh:443", "nodejs.org:443", "registry.npmjs.org:443"]),
        ("build-artifact", ["files.pythonhosted.org:443", "releases.astral.sh:443"]),
        ("build-artifact", ["sh.rustup.rs:443", "index.crates.io:443"]),
        ("shell-test", ["uploads.github.com:443", "archive.ubuntu.com:80"]),
        ("shell-test", ["archive.ubuntu.com:443", "azure.archive.ubuntu.com:80"]),
        ("shell-test", ["security.ubuntu.com:80", "security.ubuntu.com:443"]),
        ("release-recover", ["pypi.org:443", "registry.npmjs.org:443", "ghcr.io:443"]),
        ("release-recover", ["pkg-containers.githubusercontent.com:443"]),
        ("release-recover", ["uploads.github.com:443", "oauth2.sigstore.dev:443"]),
        ("release-recover", [ATTESTATION_STORE]),
        ("runner-governor", ["api.github.com:443", "clireleases.blacksmith.sh:443"]),
        ("runner-governor", ["backend.blacksmith.sh:443"]),
    ],
)
def test_preset_lists_the_hosts_its_jobs_reach(name: str, wanted: list[str]) -> None:
    """Each preset lists every exact host its documented jobs reach."""
    assert_that(hosts(name)).contains(*wanted)


@pytest.mark.parametrize(
    ("name", "unwanted"),
    [
        ("ai-review", ["api.anthropic.com", "api.openai.com", "cursor.sh"]),
        ("docker", ["get.trivy.dev", "check.trivy.dev", "oauth2.sigstore.dev"]),
        ("docker", ["storage.googleapis.com"]),
        ("playwright", ["azureedge.net"]),
        ("rust-release", ["pypi.org:443", "semgrep.dev:443"]),
        ("runner-governor", ["get.blacksmith.sh"]),
        ("release-version-pr", ["sigstore"]),
        ("npm-publish", ["*"]),
        ("release-recover", ["*"]),
        ("external-canary", ["*"]),
    ],
)
def test_preset_leaves_out_hosts_its_jobs_never_need(
    name: str, unwanted: list[str]
) -> None:
    """No host of a preset contains a fragment its jobs must never reach."""
    for host in hosts(name):
        for fragment in unwanted:
            assert_that(host).described_as(name).does_not_contain(fragment)


def test_docker_preset_carries_trivy_and_attestation_hosts() -> None:
    """Docker builds reach Trivy's mirror, OIDC and both Sigstores (#1081)."""
    for host in (
        "release-assets.githubusercontent.com",
        "mirror.gcr.io",
        "token.actions.githubusercontent.com",
        "fulcio.sigstore.dev",
        "rekor.sigstore.dev",
        "timestamp.sigstore.dev",
        "tuf-repo-cdn.sigstore.dev",
        "fulcio.githubapp.com",
        "timestamp.githubapp.com",
    ):
        assert_that(hosts("docker")).contains(f"{host}:443")


@pytest.mark.parametrize(
    ("name", "base", "extra"),
    [
        (
            "dependency-review",
            "github-tooling",
            ["api.securityscorecards.dev:443", "api.deps.dev:443"],
        ),
        ("ghcr-cleanup", "github-tooling", ["ghcr.io:443"]),
        ("sbom-upload", "github-tooling", ["tuf-repo-cdn.sigstore.dev:443"]),
        ("github-results", "github-minimal", expected_results_storage_hosts()),
    ],
)
def test_preset_is_exactly_its_base_plus_extra_hosts(
    name: str, base: str, extra: list[str]
) -> None:
    """A narrow preset is its base preset plus exactly the listed hosts (#1824)."""
    assert_that(hosts(name)).is_equal_to([*hosts(base), *extra])


def test_narrow_bases_stay_narrow() -> None:
    """The narrow bases carry no Sigstore, blob storage or layer host."""
    assert_that(" ".join(hosts("github-tooling"))).does_not_contain("sigstore.dev")
    assert_that(" ".join(hosts("github-minimal"))).does_not_contain("blob")
    assert_that(hosts("ghcr-cleanup")).does_not_contain(
        "pkg-containers.githubusercontent.com:443"
    )


@pytest.mark.parametrize(
    ("name", "exact"),
    [
        ("duplication-scan", ["github.com:443", "api.github.com:443"]),
        ("external-canary", ["github.com:443", "api.github.com:443"]),
    ],
)
def test_token_holding_presets_reach_only_the_github_api(
    name: str, exact: list[str]
) -> None:
    """Presets holding a foreign token reach the GitHub API only (#1074, #1475)."""
    assert_that(hosts(name)).is_equal_to(exact)


def test_private_sigstore_group_is_in_every_attesting_preset_only() -> None:
    """GitHub's private Sigstore group is in the attesting presets and no other."""
    assert_that(PRESETS.group("private-sigstore")).is_equal_to(
        ["fulcio.githubapp.com:443", "timestamp.githubapp.com:443"],
    )
    counts = {name: sum("githubapp.com" in h for h in hosts(name)) for name in NAMES}
    assert_that(set(counts.values())).is_subset_of({0, 2})
    with_group = [name for name, count in counts.items() if count == 2]
    assert_that(with_group).is_equal_to(
        ["docker", "python-dist", "sbom", "sbom-private", "rust-release"],
    )


def test_docker_hub_blob_is_the_only_aws_host() -> None:
    """Only the Docker Hub presets reach AWS, and only the exact bucket host (#1269)."""
    for name in NAMES:
        aws = [host for host in hosts(name) if "amazonaws.com" in host]
        wanted = [DOCKER_BLOB] if name in DOCKER_HUB_PRESETS else []
        assert_that(aws).described_as(name).is_equal_to(wanted)
    for name in DOCKER_HUB_PRESETS:
        assert_that(hosts(name)).contains(
            "registry-1.docker.io:443", "auth.docker.io:443"
        )


def test_python_presets_use_the_real_upload_hosts() -> None:
    """PyPI and TestPyPI uploads go to upload.pypi.org and test.pypi.org."""
    for name in ("pypi", "python-dist"):
        assert_that(hosts(name)).contains("upload.pypi.org:443", "test.pypi.org:443")
        assert_that(hosts(name)).does_not_contain("upload.test.pypi.org:443")


def test_release_version_pr_is_github_tooling_plus_bump_registries() -> None:
    """The version-PR default adds only the ecosystem bump registries (#1093)."""
    tooling = hosts("github-tooling")
    assert_that(len(tooling)).is_greater_than_or_equal_to(8)
    assert_that(hosts("release-version-pr")).contains(*tooling)
    assert_that(hosts("release-version-pr")).contains(
        "uploads.github.com:443",
        "pypi.org:443",
        "files.pythonhosted.org:443",
        "static.rust-lang.org:443",
        "crates.io:443",
        "static.crates.io:443",
        "index.crates.io:443",
    )
    for publish in ("upload.pypi.org:443", "test.pypi.org:443"):
        assert_that(hosts("release-version-pr")).does_not_contain(publish)


def test_version_pr_reusable_defaults_to_release_version_pr() -> None:
    """reusable-release-version-pr.yml defaults egress-preset to release-version-pr."""
    workflow = ROOT / ".github" / "workflows" / "reusable-release-version-pr.yml"
    assert_that(input_default(workflow, "egress-preset")).is_equal_to(
        "release-version-pr"
    )


def test_every_preset_resolves_without_duplicates() -> None:
    """Every preset lists at least one host and no host twice; unknown names raise."""
    assert_that(len(NAMES)).is_greater_than_or_equal_to(20)
    assert_that(NAMES).does_not_contain_duplicates()
    for name in NAMES:
        assert_that(hosts(name)).described_as(name).is_not_empty()
        assert_that(hosts(name)).described_as(name).does_not_contain_duplicates()
    with pytest.raises(egress_presets.PresetError, match="unknown egress preset"):
        PRESETS.hosts("not-a-preset")
    with pytest.raises(egress_presets.PresetError, match="unknown egress preset"):
        PRESETS.own_hosts("typo")


def test_results_storage_only_through_the_flag() -> None:
    """Only the three storage presets add the shards, never as own hosts (#1623)."""
    assert_that(list(PRESETS.storage_presets)).is_equal_to(STORAGE_PRESETS)
    storage = list(PRESETS.storage_hosts)
    for name in NAMES:
        own = PRESETS.own_hosts(name)
        assert_that(" ".join(own)).described_as(name).does_not_contain(
            "productionresultssa"
        )
        uses = name in STORAGE_PRESETS
        assert_that(PRESETS.uses_results_storage(name)).is_equal_to(uses)
        assert_that(hosts(name)).is_equal_to([*own, *storage] if uses else own)


def test_results_storage_is_exactly_the_published_shards() -> None:
    """The storage hosts are exactly GitHub's productionresultssa shards (#1495)."""
    assert_that(list(PRESETS.storage_hosts)).is_equal_to(
        expected_results_storage_hosts()
    )


def test_every_blob_entry_is_a_results_shard_or_the_attestation_store() -> None:
    """Blob hosts are the full shard list or GitHub's attestation store (#1824)."""
    with_blob, with_store = [], []
    for name in NAMES:
        blob = sorted(
            host
            for host in hosts(name)
            if "blob.core.windows.net" in host and host != ATTESTATION_STORE
        )
        if ATTESTATION_STORE in hosts(name):
            with_store.append(name)
        if blob:
            with_blob.append(name)
            assert_that(blob).described_as(name).is_equal_to(
                sorted(expected_results_storage_hosts()),
            )
    assert_that(with_blob).is_equal_to(STORAGE_PRESETS)
    assert_that(with_store).is_equal_to(["npm-publish", "release-recover"])


def test_no_wildcard_under_a_public_registration_domain() -> None:
    """No preset carries a wildcard anyone could register a host under (#1495)."""
    for name in NAMES:
        assert_that(public_registration_wildcards(hosts(name))).described_as(
            name
        ).is_empty()


def test_wildcard_checker_flags_each_domain_and_spares_exact_hosts() -> None:
    """The wildcard guard matches every listed domain and S3 style (#1644)."""
    flagged = [f"*.{domain}:443" for domain in PUBLIC_REGISTRATION_DOMAINS] + [
        f"{pattern}:443"
        for pattern in (
            "productionresultssa*.blob.core.windows.net",
            "*.s3.dualstack.us-east-1.amazonaws.com",
            "docker-images-*.s3.dualstack.us-east-1.amazonaws.com",
            "*.s3.dualstack.eu-central-1.amazonaws.com",
            "*.s3.us-west-2.amazonaws.com",
            "*.s3.ap-southeast-2.amazonaws.com",
            "*.s3.us-gov-west-1.amazonaws.com",
            "*.eu-central-1.amazonaws.com",
            "*.dualstack.eu-central-1.amazonaws.com",
            "*.s3-us-west-2.amazonaws.com",
            "*.s3-accelerate.amazonaws.com",
            "*.s3-website-us-east-1.amazonaws.com",
            "*.dkr.ecr.us-east-1.amazonaws.com",
            "*-accelerate.amazonaws.com",
            "*.amazonaws.com",
            "*.com",
            "*.web.core.windows.net",
            "*.queue.core.windows.net",
            "*.core.windows.net",
            "*.windows.net",
            "*",
        )
    ]
    for entry in flagged:
        assert_that(public_registration_wildcards([entry])).is_equal_to([entry])
    spared = [
        "productionresultssa13.blob.core.windows.net:443",
        DOCKER_BLOB,
        "docker-images-prod.s3.us-east-1.amazonaws.com:443",
        "docker-images-prod.s3.amazonaws.com:443",
        "*.actions.githubusercontent.com:443",
        "*.blob.core.windows.net.example:443",
    ]
    assert_that(public_registration_wildcards(spared)).is_empty()


def test_every_exact_public_registration_host_is_pinned() -> None:
    """An exact host on such a domain needs evidence and a pin (#1644)."""
    for name in NAMES:
        assert_that(unpinned_public_registration_hosts(hosts(name))).described_as(
            name
        ).is_empty()


def test_every_pin_is_still_used() -> None:
    """A pin for a host no preset lists any more is stale."""
    used = {host for name in NAMES for host in hosts(name)}
    for host in PINNED_PUBLIC_REGISTRATION_HOSTS:
        assert_that(used).described_as("pinned but unused").contains(host)


def test_pin_checker_flags_new_hosts_and_spares_pinned_ones() -> None:
    """The pin guard reports every unpinned host and no pinned one."""
    new = [
        "evil.blob.core.windows.net:443",
        "productionresultssa200.blob.core.windows.net:443",
        "other-bucket.s3.dualstack.us-east-1.amazonaws.com:443",
        "sts.us-east-1.amazonaws.com:443",
        "site.web.core.windows.net:443",
        "app.vercel.app:443",
        "vercel.app:443",
    ]
    assert_that(unpinned_public_registration_hosts(new)).is_equal_to(new)
    known = [
        DOCKER_BLOB,
        ATTESTATION_STORE,
        "storage.googleapis.com:443",
        "productionresultssa0.blob.core.windows.net:443",
        "productionresultssa199.blob.core.windows.net:443",
        "github.com:443",
        "amazonaws.com.example:443",
    ]
    assert_that(unpinned_public_registration_hosts(known)).is_empty()


def test_docs_and_examples_list_the_full_storage_shards() -> None:
    """The full results-host lists in the docs and examples match the preset."""
    pattern = re.compile(r"productionresultssa[0-9]+\.blob\.core\.windows\.net:443")
    expected = sorted(PRESETS.storage_hosts)
    for relative in (
        "docs/contract/pypi.md",
        "examples/publish-python-release.yml",
        "examples/publish-npm-set.yml",
    ):
        found = pattern.findall((ROOT / relative).read_text(encoding="utf-8"))
        assert_that(sorted(found)).described_as(relative).is_equal_to(expected)


def test_no_preset_or_document_names_the_bare_actions_host() -> None:
    """actions.githubusercontent.com has no A record; it reverts the agent (#1203)."""
    bare = re.compile(r"(^|[^.a-zA-Z0-9-])actions\.githubusercontent\.com:443")
    for name in NAMES:
        assert_that(hosts(name)).does_not_contain("actions.githubusercontent.com:443")
    for top in ("docs", "examples", ".github"):
        for path in sorted((ROOT / top).rglob("*")):
            if not path.is_file():
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            assert_that(bare.search(text)).described_as(str(path)).is_none()


def test_hook_approved_hosts_are_exactly_the_approved_pair() -> None:
    """A caller may add only the owner-approved hosts to the hook job (#1753)."""
    approved = list(PRESETS.hook_approved)
    assert_that(approved).is_equal_to(
        ["registry.npmjs.org:443", "release-assets.githubusercontent.com:443"],
    )
    canonical = re.compile(
        r"[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+:443"
    )
    for entry in approved:
        assert_that(canonical.fullmatch(entry)).described_as(entry).is_not_none()
        host = entry.removesuffix(":443")
        for domain in PUBLIC_REGISTRATION_DOMAINS:
            assert_that(host_under(host, domain)).described_as(entry).is_false()
    assert_that(approved).does_not_contain_duplicates()


def provider_hosts(provider: str, transport: str, *auth: str) -> list[str]:
    """Return the AI review matrix's egress hosts for one tuple.

    Without ``auth`` the matrix's default authentication for the pair is used.
    """
    script = (
        'source "$0"; if (($# > 2)); then a=$3; else '
        'a="$(ai_review_default_auth "$1" "$2")"; fi; '
        'ai_review_matrix_field "$1" "$2" "$a" 8'
    )
    completed = subprocess.run(
        ["bash", "-c", script, str(MATRIX), provider, transport, *auth],
        capture_output=True,
        text=True,
        check=True,
    )
    return completed.stdout.split()


@pytest.mark.parametrize(
    ("provider", "transport", "auth", "wanted", "unwanted"),
    [
        (
            "anthropic",
            "api",
            (),
            ["api.anthropic.com:443"],
            ["api.openai.com", "cursor.sh", "registry.npmjs.org"],
        ),
        (
            "cursor",
            "cli",
            (),
            [
                "downloads.cursor.com:443",
                "api2.cursor.sh:443",
                "api3.cursor.sh:443",
                "agentn.global.api5.cursor.sh:443",
                "repo42.cursor.sh:443",
            ],
            ["api.anthropic.com", "api.openai.com"],
        ),
        (
            "openai",
            "api",
            (),
            ["api.openai.com:443"],
            ["nodejs.org", "registry.npmjs.org"],
        ),
        (
            "openai",
            "cli",
            (),
            [
                "chatgpt.com:443",
                "auth.openai.com:443",
                "nodejs.org:443",
                "registry.npmjs.org:443",
            ],
            ["api.openai.com"],
        ),
        (
            "openai",
            "cli",
            ("api_key",),
            ["api.openai.com:443"],
            ["chatgpt.com", "auth.openai.com"],
        ),
    ],
)
def test_ai_review_provider_hosts_are_tuple_scoped(
    provider: str,
    transport: str,
    auth: tuple[str, ...],
    wanted: list[str],
    unwanted: list[str],
) -> None:
    """Each provider and transport reaches its own hosts and no other provider's."""
    found = provider_hosts(provider, transport, *auth)
    assert_that(found).contains(*wanted)
    for fragment in unwanted:
        assert_that(" ".join(found)).does_not_contain(fragment)


@pytest.mark.parametrize(
    ("provider", "transport"),
    [
        ("", ""),
        ("cursor", "api"),
        ("anthropic", "grpc"),
        ("openai", "grpc"),
        ("anthropic", ""),
        ("cursor", ""),
        ("openai", ""),
    ],
)
def test_ai_review_incomplete_or_unsupported_tuple_grants_nothing(
    provider: str, transport: str
) -> None:
    """An empty, incomplete or unsupported tuple never broadens egress."""
    assert_that(provider_hosts(provider, transport)).is_empty()

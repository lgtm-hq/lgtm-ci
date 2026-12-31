# Matrix aggregation waits for the artifact listing (#803)

<!-- Begin guidance -->

`reusable-test-python.yml`, `reusable-test-node.yml` and
`reusable-rust-test.yml` collect per-leg results into one aggregate job.
GitHub's artifact listing is eventually consistent: a leg whose upload
reported success can be absent from the run's artifact list for tens of
seconds, and downloading a listed artifact can return HTTP 404 for minutes. A
one-shot download then fails the aggregate with
`Expected 2 matrix summaries, found 1` on a run whose legs all passed.

The aggregate job therefore runs `scripts/ci/actions/wait-for-artifacts.sh`
before aggregating. It polls
`GET /repos/{owner}/{repo}/actions/runs/{run_id}/artifacts` until the count of
artifacts matching the matrix pattern (`<artifact-prefix>-results-*`, see
[Calling a language test reusable twice in one run](artifacts.md#calling-a-language-test-reusable-twice-in-one-run-1091))
reaches the matrix size (from the `prepare` job's `matrix-count` output),
backing off 2/4/8/16/30 s within a 90 s
budget, then downloads each listed artifact over the REST zip endpoint and
checks it against the listing's sha256 `digest` before extracting. Every API
call runs under a 30 s bound, SIGKILL 10 s later, so a stalled request cannot
burn the job budget; when a leg already failed the budget drops to 10 s, since a
leg that never uploaded will not appear. The bound is a `timeout` binary (or
`gtimeout`) when one is on `PATH`: GNU coreutils, or the BSD `timeout` of newer
macOS releases, which takes the same arguments and gives the same statuses. On
a runner with neither, such as the hosted macOS images, it is a perl watchdog
with the same signals and exit statuses (#1729,
`scripts/ci/lib/bounded-run.sh`, which runs the program
`scripts/ci/libexec/bounded_run_watchdog.pl`; the aggregate jobs check
out all of `scripts/ci/`, so the program is on the runner, and a missing or
uncompilable one counts as no bound). The watchdog's perl runs with every `PERL*`
variable removed, so none of them can preload code into it; it refuses bounds below 0.001 s and
caps them at 100,000,000 s (the largest interval timer macOS accepts), and
when the command exits it also kills what is left of the command's process
group, which coreutils `timeout` does not. With no usable perl either the
step fails rather than run unbounded. The retry is narrow on purpose:

<!-- markdownlint-disable MD013 -- behaviour column exceeds default line length -->

| Condition                                                                                                     | Behaviour                                                                                                                                                                                                                              |
| ------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Listing shows fewer than expected                                                                             | retried for up to 90 s, then the failure names the missing legs                                                                                                                                                                        |
| HTTP 404 downloading an id the listing returned                                                               | retried for up to 300 s (#1995)                                                                                                                                                                                                        |
| Listing or download answers HTTP 500, 502, 503 or 504 (#1606)                                                 | retried for up to 90 s, with the answers seen and attempt count reported on failure                                                                                                                                                    |
| Two artifacts with one name                                                                                   | never chosen between: neither is downloaded, and the report is red (see [which results count](../contract/results-v2-accepted.md)). After a re-run retried for up to 90 s, because a result that was just replaced can still be listed |
| A name outside the matrix                                                                                     | ignored: it belongs to another call                                                                                                                                                                                                    |
| Any other listing/download error (401, 403, other 4xx), timeout, digest mismatch, corrupt or escaping archive | fails at once                                                                                                                                                                                                                          |

<!-- markdownlint-enable MD013 -->

One clock covers listing and every download. Only HTTP 404 on a listed
artifact can extend retries past 90 s. The 300 s limit includes time already
spent listing and downloading earlier artifacts. If a leg failed, all retries
stop at 10 s. A 404 followed by a 503 advances the same backoff schedule,
but the 503 gets no retry once the shorter window has elapsed.

The script reads the status from a complete `gh` error line such as
`gh: HTTP 503` or `gh: <message> (HTTP 404)`. The same digits in an artifact id, a
name or a URL, do not count, and any other `gh:` error line next to it (a
401 or 403, or an error the script does not know) makes the failure fatal at
once. Each failed attempt's file is deleted before the next one, and the
digest and archive checks run once, on the download that succeeded.

The final attempt can take up to 30 s plus 10 s to stop it. A persistent
404 fails with `Artifact <name> (id <id>) was uploaded but still not
downloadable after <n> seconds`. Check the egress report linked from the
aggregate job's harden-runner summary. If it identifies the download host,
record only the hostname and the reported outcome. The redirect URL can
contain a signed token.

When the budget ends on a server error, the job fails with
`Download of artifact <name> (id <id>) still answered HTTP <code> after
<n> attempts over <s>s (answers seen: …); a transient
GitHub server error outlasted the wait budget (#1606)`; a listing that keeps
answering a server error fails with `Artifact listing still answered HTTP
<code> after <n> polls over <s>s …`.

Aggregation then runs once against the downloaded set with its existing
strictness (#1058). The happy path adds one API call and no sleep. The ids
of artifacts do not rise with time, so of two with one name nobody can tell
the newer one. `actions/download-artifact` takes one without a word, and this
script takes none.

The sharded path of `reusable-test-shell.yml` is affected by the same race
and runs the script in a lighter mode: listing only (empty `DOWNLOAD_DIR`),
expecting `coverage-shards` TAP artifacts, as a `continue-on-error` pre-check
ahead of its existing best-effort downloads — once for the TAP artifacts and
once for the coverage artifacts, which upload later. Each listing gets at
most 90 s of retries and a final bounded call. Together with both sets of
download backoffs, that reserves at most 2 × (90 + 40 + 15 + 45) = 380 s
of the 600 s job, leaving 220 s for the downloads themselves, setup,
aggregation and cleanup. The strict shard count in
`run-bats-tests.sh` stays the verdict there; the wait's log names the shard a
permanent under-count is missing. The artifact pattern is
`<artifact-prefix>-test-results-<comment-marker>-shard-*`, so keep the marker
free of glob characters (`*`, `?`, `[`); the prefix is validated.

This is why these workflows request `actions: read` on the job that collects:
`GITHUB_TOKEN` cannot read the artifact listing without it, and a reusable
workflow's request is validated statically, so every caller must grant
`actions: read` alongside `contents: read` and `pull-requests: write`. The
job previously used only `actions/download-artifact`, which authenticates with
the per-run runtime token, so the scope was deliberately absent (#730).

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-rust-test`](../reference/reusable-rust-test.md)
- [`reusable-test-node`](../reference/reusable-test-node.md)
- [`reusable-test-python`](../reference/reusable-test-python.md)
- [`reusable-test-shell`](../reference/reusable-test-shell.md)

[Back to Reusable Workflows](../reusable-workflows.md)

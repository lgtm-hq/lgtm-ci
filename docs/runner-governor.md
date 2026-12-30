# Runner governor

The governor lets private repositories use Blacksmith while its free minutes
last, and GitHub's runners after that, without ever paying for minutes. Every
hour `runner-governor.yml` sets one value, the organisation variable
`LGTM_CI_RUNNER`:

1. Blacksmith has no $0 spend limit that blocks new jobs, or that limit is
   reached: `ubuntu-26.04`.
2. Fewer than 2,700 of the 3,000 free Blacksmith minutes are used in the billing
   period that Blacksmith's limit names: `blacksmith-2vcpu-ubuntu-2604`.
3. Otherwise: `ubuntu-26.04`.

A new period starts at zero, so its first run switches back. The
governor itself always runs on GitHub's runner. It does not read GitHub's
usage: GitHub is the last choice either way.

## What keeps it free

Two limits outside this code do that; the governor only avoids running into
them. It checks the Blacksmith limit on every run and never the GitHub budget.

- **Blacksmith:** with a $0 GitHub Actions limit set to **Block new work**,
  "you're never charged for runner minutes"
  ([spend limits](https://docs.blacksmith.sh/blacksmith-administration/spend-limits.md)).
  Jobs past the free minutes **fail**; Blacksmith neither queues them nor sends
  them to GitHub. The governor reads the limit on every run and picks Blacksmith
  only while it is in force.
- **GitHub:** with a $0 Actions budget and **Stop usage when budget limit is
  reached**, GitHub refuses private jobs once the included usage is spent
  ([budgets](https://docs.github.com/en/billing/how-tos/set-up-budgets)).

The Blacksmith limit covers runner minutes only. Sticky disks and Docker layer
caching are billed separately, and a total spend limit only notifies.

## What people see

| Situation                            | Private repositories                                                   |
| ------------------------------------ | ---------------------------------------------------------------------- |
| Free Blacksmith minutes left         | Jobs run on Blacksmith                                                 |
| Blacksmith budget used               | New jobs run on GitHub; running jobs finish where they are             |
| Free minutes ran out before a switch | Jobs fail with "spend limit was reached"; re-run them after the switch |
| GitHub's included usage is spent too | GitHub does not start the jobs until its next billing cycle            |
| The governor cannot read a value     | The runner stays as it was; the run is red and opens an issue          |

If a re-run after the switch still goes to Blacksmith, start a new run instead.

The 300-minute buffer has to cover what runs between two switches. That is five
2-vCPU jobs running without a break for an hour; a 4-vCPU job counts double.
GitHub can delay scheduled runs, so lower the budget if jobs hit the limit.

## Failed or implausible readings

These fail the run and write nothing: a failed command, a missing spend limit
entry, a number that is negative or not a number, a job count that is not a whole
number, spend limits that name different billing periods or a time without a zone,
usage for another period, or jobs without minutes. The last two matter because the
Blacksmith CLI prints `0` for a field its server leaves out.

A clear sign of cost comes first. When one spend limit is missing its $0, its
block or its enforcement, or is already reached, the runner goes to GitHub even
if another value cannot be read.

The way back to GitHub needs less: it also works when somebody made the variable
visible to all repositories, which stops a switch to Blacksmith.

If the governor stays broken while Blacksmith is selected, the $0 limit still
prevents charges; the cost is failed jobs. A limit that somebody removes is
noticed at the next successful run, not before.

## The minute unit

`usage-contract.json` divides `summary.billing_minutes` by 2:

- `blacksmith usage --help`: "a 2-vCPU Linux job running one wall-clock minute
  records 2 billable minutes". `billing_minutes` is that number after the
  platform rate (macOS 6.67, Windows 2, ARM 0.625, x64 Linux 1).
- [Blacksmith's FAQ](https://docs.blacksmith.sh/blacksmith-runners/overview.md)
  gives 3,000 free **x64 2 vCPU minutes** a month; 10 minutes on 4 vCPUs use 20.

So 3,000 free minutes are 6,000 `billing_minutes`. The FAQ's ARM, Windows and
macOS examples give the same factor, and the tests check each of them. This
comes from the documentation; compare it once with the dashboard, as below.
Set `verified` to `false` to stop all switching if it ever turns out wrong.

## Set-up

In Blacksmith and GitHub billing:

1. Blacksmith **Settings > Spend limits > GitHub Actions**: limit $0, **When
   reached: Block new work**.
2. GitHub organisation billing: an Actions budget of $0 that stops usage.
3. The Blacksmith GitHub App installed on every repository that will switch.

In GitHub Actions:

| Kind                  | Name                              | Value                                          |
| --------------------- | --------------------------------- | ---------------------------------------------- |
| Secret on lgtm-ci     | `BLACKSMITH_ORG_TOKEN`            | Blacksmith organisation token                  |
| Secret on lgtm-ci     | `RUNNER_GOVERNOR_APP_ID`          | ID of the governor's GitHub App                |
| Secret on lgtm-ci     | `RUNNER_GOVERNOR_APP_PRIVATE_KEY` | Private key of that App                        |
| Organisation variable | `LGTM_CI_RUNNER`                  | `ubuntu-26.04`, visible to **selected** repos  |
| Variable on lgtm-ci   | `LGTM_CI_RUNNER_GOVERNOR_ENABLED` | `true` to switch on                            |
| Optional, on lgtm-ci  | `LGTM_CI_RUNNER_BUDGET_MINUTES`   | Minutes before the switch, 0 to 3000 (`2700`)  |
| Optional, on lgtm-ci  | `LGTM_CI_RUNNER_BLACKSMITH_LABEL` | Another Blacksmith label; larger ones use more |

The App needs one permission, organisation **Variables: read and write**, and an
installation on lgtm-ci. Remove Administration and access to other repositories
from an App made for an older version. `LGTM_CI_RUNNER_MODE` and other settings
that are not in the table have no effect any more: delete them.

The selected repositories of `LGTM_CI_RUNNER` are the opt-in list. An
administrator owns it; the governor sends only the value and refuses a variable
that is open to all repositories. A repository is ready when its lgtm-ci pin
reads the variable (v0.80.0 or later) and its own jobs use
`${{ vars.LGTM_CI_RUNNER || 'ubuntu-26.04' }}`. The runner receives the job's
credentials, so opt in only repositories whose secrets Blacksmith may handle.

## Switch on

1. Finish the set-up above, without `LGTM_CI_RUNNER_GOVERNOR_ENABLED`.
2. Run **Maintenance - Runner Governor** by hand. Until the variable is `true`,
   every run is a dry run: it prints the minutes, the reason and the switch it
   would make, and changes nothing.
3. Compare the minutes with the Blacksmith usage page for this period, once some
   jobs have run there: 0 against 0 proves nothing about the unit. If the
   run says there is no $0 limit although you set one, stop: compare
   `blacksmith usage limits --group runners` with what `paid_use_risk` reads.
4. Set `LGTM_CI_RUNNER_GOVERNOR_ENABLED` to `true`.

lgtm-ci is public, so everybody can read the used minutes in the run's log and
summary. No repository names, amounts or raw answers are printed, nor the value
the variable had.

## Switch off

Delete `LGTM_CI_RUNNER_GOVERNOR_ENABLED` **and** set `LGTM_CI_RUNNER` to
`ubuntu-26.04`; the governor leaves the last value in place. To take out one
repository, remove it from the variable's selected repositories.

## Verified artifact and manual pin updates

There is no version feed for Renovate, so `scripts/ci/versions.env` pins the CLI
version and its SHA-256 by hand. For an update:

1. Download `https://clireleases.blacksmith.sh/cli/v<version>/linux/amd64/blacksmith`
   and the `.sha256` file next to it, and check that they match.
2. Read `blacksmith usage --help` and `blacksmith usage limits --help` of the new
   version for changed units or fields.
3. Change version and digest together, then do a dry run.

The installer checks the committed digest, never the downloaded one, and runs on
Linux x64 only.

/**
 * Provenance stamped on the agent artifacts (llms.txt, llms/adopt.txt,
 * catalog.json): which release the docs describe and which commit built them.
 */
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { REPO_ROOT } from "./contract.mjs";

/** Version of the agent artifact formats; bump when a field changes meaning. */
export const ARTIFACT_SCHEMA_VERSION = 1;

export const CHANNELS = Object.freeze(["production", "preview", "local"]);

/**
 * Latest released version in CHANGELOG.md (the first `## [X.Y.Z]` heading).
 * @returns {string}
 */
export function latestReleasedVersion(root = REPO_ROOT) {
  const changelog = readFileSync(join(root, "CHANGELOG.md"), "utf8");
  const version = /^## \[(\d+\.\d+\.\d+)\]/m.exec(changelog)?.[1];
  if (!version) throw new Error("CHANGELOG.md has no released version heading");
  return version;
}

/**
 * Full commit SHA of the checkout being built: HEAD of the repository, which
 * is what was built. GITHUB_SHA is not used: a workflow_run deploy checks out
 * the triggering commit while GITHUB_SHA names the newest main commit.
 */
export function buildCommitSha(root = REPO_ROOT) {
  const sha = execFileSync("git", ["rev-parse", "HEAD"], { cwd: root, encoding: "utf8" }).trim();
  if (!/^[0-9a-f]{40}$/.test(sha)) throw new Error(`git rev-parse HEAD returned ${sha}`);
  return sha;
}

/**
 * Where the build is published: production for a build on main started by a
 * push, a manual run or a workflow_run (the Pages deploy, whose build job
 * admits only a successful Site quality run of main from this repository;
 * a workflow_run always runs on the default branch), preview for any other
 * CI run, local outside CI.
 */
export function buildChannel(env = process.env) {
  if (!env.GITHUB_ACTIONS) return "local";
  const onMain = env.GITHUB_REF === "refs/heads/main";
  const event = env.GITHUB_EVENT_NAME ?? "";
  if (onMain && ["push", "workflow_dispatch", "workflow_run"].includes(event)) return "production";
  return "preview";
}

/**
 * The channel a build must stamp: SITE_EXPECTED_CHANNEL when the workflow
 * names one (the Pages build sets production), else the one derived above.
 */
export function expectedChannel(env = process.env) {
  const named = env.SITE_EXPECTED_CHANNEL ?? "";
  if (named && !CHANNELS.includes(named)) {
    throw new Error(`SITE_EXPECTED_CHANNEL must be one of ${CHANNELS.join(", ")}`);
  }
  return named || buildChannel(env);
}

/** All provenance fields at once. */
export function provenance() {
  return {
    schema_version: ARTIFACT_SCHEMA_VERSION,
    version: latestReleasedVersion(),
    commit_sha: buildCommitSha(),
    channel: buildChannel(),
  };
}

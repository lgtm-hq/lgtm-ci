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

/** Latest released version in CHANGELOG.md (the first `## [X.Y.Z]` heading). */
export function latestReleasedVersion(root = REPO_ROOT) {
  const changelog = readFileSync(join(root, "CHANGELOG.md"), "utf8");
  const match = /^## \[(\d+\.\d+\.\d+)\]/m.exec(changelog);
  if (!match) throw new Error("CHANGELOG.md has no released version heading");
  return match[1];
}

/** Full commit SHA of the checkout being built. */
export function buildCommitSha(env = process.env, root = REPO_ROOT) {
  const fromEnv = env.GITHUB_SHA ?? "";
  if (/^[0-9a-f]{40}$/.test(fromEnv)) return fromEnv;
  const sha = execFileSync("git", ["rev-parse", "HEAD"], { cwd: root, encoding: "utf8" }).trim();
  if (!/^[0-9a-f]{40}$/.test(sha)) throw new Error(`git rev-parse HEAD returned ${sha}`);
  return sha;
}

/**
 * Where the build is published: production for a push to main, preview for
 * any other CI run, local outside CI.
 */
export function buildChannel(env = process.env) {
  if (!env.GITHUB_ACTIONS) return "local";
  if (env.GITHUB_EVENT_NAME === "push" && env.GITHUB_REF === "refs/heads/main") return "production";
  if (env.GITHUB_EVENT_NAME === "workflow_dispatch" && env.GITHUB_REF === "refs/heads/main") {
    return "production";
  }
  return "preview";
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

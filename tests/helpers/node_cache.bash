#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Exercise the Node facades' actual Actions expressions, including a
# root npm declaration independent of the test project's package manager.

check_node_cache_contract() {
	require_python_yaml
	run "$PY" - "$1" "$2" "${PROJECT_ROOT}/tests/helpers" <<'PY'
import sys
import yaml

sys.path.insert(0, sys.argv[3])
from gha_expr import evaluate, render

with open(sys.argv[1]) as stream:
    workflow = yaml.load(stream, Loader=yaml.BaseLoader)
mode = workflow["on"]["workflow_call"]["inputs"]["cache-mode"]
jobs = workflow["jobs"]
job = jobs[sys.argv[2]]
steps = job["steps"]
print(mode["type"], mode["required"], mode["default"], job["needs"])
print("after failure:", evaluate(job["if"], {"job.status": "failure"}))
guard = next(s for s in jobs["prepare"]["steps"] if s["name"] == "Validate cache-mode")
print(guard["run"], guard["env"]["CACHE_MODE"], guard.get("if"), guard.get("continue-on-error"))
resolver = next(s for s in steps if s.get("id") == "npm-cache")
print(resolver["run"])
for name, other in jobs.items():
    if name != sys.argv[2]:
        for step in other.get("steps", []):
            if step.get("uses", "").startswith(("actions/cache", "actions/setup-node@",
                                                "oven-sh/setup-bun@", "pnpm/action-setup@")):
                print("unexpected setup outside test job", name)

# Print the complete cache action inputs. Extra fallback keys, lookup-only,
# fail-on-cache-miss or any new save step must change the observed contract.
for step in steps:
    if step.get("uses", "").startswith("actions/cache"):
        args = step["with"]
        print(step["name"], *sorted(args))
        for key in ("path", "key", "restore-keys"):
            if key in args:
                print(args[key].strip())

for manager in ("npm", "pnpm", "bun", "yarn"):
    for mode in ("read-write", "restore-only", "off"):
        for npm_key in ("", "exact"):
            # The npm and pnpm split cache (#1982) keys on the same toggle; a
            # default-branch push is the only event that may save.
            context = {"inputs.package-manager": manager, "inputs.cache-mode": mode,
                       "steps.npm-cache.outputs.key": npm_key, "inputs.coverage": True,
                       "steps.pm-cache.outputs.key": npm_key,
                       "steps.default-branch-push.outputs.default-branch-push": "true",
                       "inputs.upload-pages-coverage-html": True}
            active = []
            for step in steps:
                action = step.get("uses", "").split("@")[0]
                name = step["name"]
                if not (action.startswith("actions/cache") or action in
                        ("actions/setup-node", "oven-sh/setup-bun", "pnpm/action-setup")
                        or name in ("Install dependencies", "Prune pnpm store")
                        or step.get("id") in
                        ("npm-cache", "bun-cache", "pm-cache", "default-branch-push")):
                    continue
                if not evaluate(step.get("if", "true"), context):
                    # A skipped step sets no outputs for the steps after it.
                    prefix = f"steps.{step.get('id')}.outputs."
                    context = {k: v for k, v in context.items() if not k.startswith(prefix)}
                    continue
                args = step.get("with", {})
                if action == "actions/setup-node":
                    active.append("node=" + str(render(args["package-manager-cache"], context)))
                    if "cache" in args or "cache-dependency-path" in args:
                        active.append("explicit-cache")
                elif action == "oven-sh/setup-bun":
                    active.append("bun-no-cache=" + str(render(args["no-cache"], context)))
                elif action == "pnpm/action-setup":
                    active.append("pnpm-cache=" + args["cache"])
                elif action.startswith("actions/cache"):
                    active.append(action + "/" + name.split()[1])
                elif name == "Prune pnpm store":
                    active.append("prune")
                elif name == "Install dependencies":
                    env = step["env"]
                    active.append("install=" + render(env["PACKAGE_MANAGER"], context)
                                  + "/" + env["FROZEN_LOCKFILE"])
                else:
                    active.append(step["id"])
            print(manager, mode, npm_key or "none", *active)
PY
	assert_success
	assert_line --index 0 "string false read-write prepare"
	assert_line --index 1 "after failure: False"
	assert_line --index 2 "bash .lgtm-ci-tooling/scripts/ci/actions/validate-cache-mode.sh \${{ inputs.cache-mode }} None None"
	assert_line --index 3 'bash .lgtm-ci-tooling/scripts/ci/actions/resolve-npm-cache.sh'
	assert_output --partial "$(
		cat <<'KEYS'
Restore npm cache key path
${{ steps.npm-cache.outputs.path }}
${{ steps.npm-cache.outputs.key }}
Restore dependency cache key path restore-keys
${{ steps.pm-cache.outputs.path }}
${{ steps.pm-cache.outputs.key }}
${{ inputs.cache-mode == 'read-write' && steps.pm-cache.outputs.prefix || '' }}
Cache bun dependencies key path restore-keys
${{ steps.bun-cache.outputs.dir }}
${{ inputs.working-directory }}/node_modules
bun-${{ runner.os }}-${{ matrix.node-version }}-${{ hashFiles('**/bun.lock', '**/bun.lockb') }}
bun-${{ runner.os }}-${{ matrix.node-version }}-
bun-${{ runner.os }}-
Restore bun dependencies key path
${{ steps.bun-cache.outputs.dir }}
${{ inputs.working-directory }}/node_modules
bun-${{ runner.os }}-${{ matrix.node-version }}-${{ hashFiles('**/bun.lock', '**/bun.lockb') }}
Save dependency cache key path
${{ steps.pm-cache.outputs.path }}
${{ steps.pm-cache.outputs.key }}
KEYS
	)"
	refute_output --partial 'unexpected setup'
	local manager key install setup write restore npm pm rw ro save prune
	for manager in npm pnpm bun yarn; do
		install="install=$manager/true"
		setup="" write="" restore="" prune=""
		case "$manager" in
		pnpm) setup=" pnpm-cache=false" prune=" prune" ;;
		bun)
			setup=" bun-no-cache=True"
			write=" bun-no-cache=False bun-cache actions/cache/bun"
			restore=" bun-cache actions/cache/restore/bun"
			;;
		esac
		for key in none exact; do
			# Bun keeps setup-node's own npm cache and its restore-only
			# resolver; npm and pnpm use the split dependency cache instead.
			npm="" pm="" rw="" ro="" save=""
			if [[ "$manager" == bun ]]; then
				rw=" node=True" ro=" node=False npm-cache"
				if [[ "$key" == exact ]]; then ro+=" actions/cache/restore/npm"; fi
			else
				rw=" node=False" ro=" node=False"
			fi
			if [[ "$manager" == npm || "$manager" == pnpm ]]; then
				pm=" pm-cache"
				if [[ "$key" == exact ]]; then
					pm+=" actions/cache/restore/dependency"
					save="$prune actions/cache/save/dependency"
				fi
			fi
			if [[ "$key" == exact && -n "$save" ]]; then
				assert_line "$manager read-write $key${rw}${setup}${pm} default-branch-push${write} $install${save}"
			else
				assert_line "$manager read-write $key${rw}${write:-$setup}${pm} $install"
			fi
			assert_line "$manager restore-only $key${ro}$setup${pm}$restore $install"
			assert_line "$manager off $key node=False$setup $install"
		done
	done
}

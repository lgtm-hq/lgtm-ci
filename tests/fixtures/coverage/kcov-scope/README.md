# One project, measured by kcov 44

Real output of the pinned kcov 44 and BATS 1.14.0, made with `run-bats-tests.sh` in a container
(#2178). The project's folder `lib` holds nine shell files (`greet.sh`, `push`, `my.pyramid.sh`,
`unrun.sh`, `posix.sh`, `sourced.sh`, `colours.bash`, `prompt.zsh`, and `greet.sh.py` beside
`greet.sh`, which is Python), and Markdown, YAML, JSON and JavaScript files with the letters `sh`
near their start.

- `before.xml`: kcov chose the files itself, as before #2178.
- `whole.xml`: with the exact list. `whole.json` is the `not-measured.json` beside it.
- `shard-0.xml` and `shard-1.xml`: the same tests in two shards, each with its list.

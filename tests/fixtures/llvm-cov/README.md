# Real LCOV records of llvm-cov

Each record in `lcov.info` counts other lines or branches than it names (#2216).

- **What they are:** single records of real reports, unchanged except for the folder in `SF:`.
- **Rust:** `indexmap`, `itertools`, `smallvec` and `winnow`, with rustc 1.101.0 and
  cargo-llvm-cov 0.9.4.
- **C++:** `fmt`, with Apple's clang 21.
- **C and Swift:** small made-up programs, one with a macro inside a function.
- **`summary.json`** is the truth: what `llvm-cov export -summary-only` says about these files,
  as covered and total. Never write it with lgtm-ci's own readers.

# Fast development feedback

The routine target is **2-3 minutes after implementing a change**. Run focused checks while working and reserve complete acceptance for milestones. This separation follows the sister project's quick/thorough workflow; it does not add automatic publishing or background jobs.

For Linux from Windows, use `python tools/verify_wsl.py` with these same selectors
or `--thorough`. It checks a content-bound candidate on native WSL storage with
independent caches and the mandatory private guard. See [platform coverage](PLATFORMS.md).
Reports retain explicit platform skip counts and reasons separately from tests
actually executed; unsupported jobs and unavailable memory measurements do not
count as Linux feature passes.

The verifier counts tests in already discovered modules before it schedules
them. Package discovery, custom loaders and skipped imports still use their
normal filename patterns. In three fresh processes per implementation, the
median time to count the same 3,150 tests fell from 5.34 to 1.19 seconds on
Windows and from 3.75 to 3.30 seconds on Linux under WSL2.

The internal Python process that starts each command loads only the standard library.
Python commands still apply their own startup settings. In five paired launches of a
command that printed one line, median elapsed time including process cleanup fell
from 0.66 to 0.44 seconds on Windows and from 0.18 to 0.17 seconds on WSL Linux.

The verifier looks up each repeated Python import or file pattern once per dependency graph.
Across 296 test modules, all 522 reachable files had the same dependencies and every
module retained the same input fingerprint in a before-and-after comparison. In
three paired runs, median time to compute default test fingerprints fell from 7.19
to 5.58 seconds on Windows and from 10.50 to 7.63 seconds on WSL Linux.

The verifier streams the executable when checking its SHA-256 before and after a run.
On a 68 MB Windows build and a 384 MB Linux build, peak Python allocation for
one hash stayed below 272 KB on each host. Three alternated reads per method
produced the same digests. Median hashing time fell from 92 to 74 ms on Windows
and from 662 to 315 ms on Linux.

The 1920 × 1080 photo benchmark builds its 16-bit light and shadow fixture
once per Python process. Reusing horizontal and vertical shadow factors
reduced median generation time from 7.89 to 5.08 seconds on Windows and
from 5.05 to 3.27 seconds on WSL Linux in three paired runs per host. All
16,588,800 source bytes matched the original in every run.

| Need | Command |
| --- | --- |
| Default change-aware check | `python tools/verify.py` |
| Selected Python modules | `python tools/verify.py --only test_session_proposals,test_session_backups` |
| One Python test | `python tools/verify.py --only test_benchmark_screen.ScreenBenchmarkTests.test_bounded_svg_rejects_changed_paint_metadata_paths_and_dimensions` |
| Library unit tests | `python tools/verify.py --rust-lib sample_store::tests` |
| Rust tests across targets | `python tools/verify.py --rust nested_transformed_clips` |
| Python and Rust together | Combine `--only` with either Rust selector |
| Fix unresolved failures | `python tools/verify.py --last-failed` |
| Explain current selection | `python tools/verify.py --list` |
| Force a focused rerun | Add `--force` to a quick command |
| Complete milestone acceptance | `python tools/verify.py --thorough` |
| Staged publication check | `python tools/check_repo.py --staged` |
| Explicit public-clone check | `python tools/verify.py --public` |

When adding test modules or changing helper imports, include `test_verification`
in the focused selection. Its dependency-boundary checks catch stale expected
consumer lists before a full CI run.

For a unit test inside `src/lib.rs` or one of its modules, `--rust-lib` runs
`cargo test --locked --lib FILTER`. Cargo can skip linking the integration-test
binaries for this check. A library-only pass has its own cache entry. Use
`--rust` when the filter also needs to cover tests under `tests/`.

The checked-in toolchain pins Rust 1.98.1, rustfmt and Clippy. Rust 1.89 is the
verified compiler minimum for the locked dependency graph and current sources;
use `cargo +1.89.0 check --locked --all-targets` for its separate compatibility
check. Toolchain installation is setup work; keep it outside the routine check
budget when provisioning a new machine.

Development and test builds keep file and line information for backtraces.
For local-variable and type inspection in a debugger, set
`CARGO_PROFILE_DEV_DEBUG=2` for that build. The verifier includes the
environment in its cache key. Switching profiles requires Cargo to build
the affected artifacts once. The development profile also optimizes the
SHA-256 dependency used to verify worker and resource contents.

Three historical source changes were replayed in two warmed checkouts on
each host. Each pair used the same locked compiler, four Cargo build workers
and the same focused test module. Times include the verifier and any retry
needed to finish a pending check.

| Source change and focused module | Windows with full symbols | Windows with line tables | WSL Linux with full symbols | WSL Linux with line tables |
| --- | ---: | ---: | ---: | ---: |
| `83a7b6f` stroke editing | 117.4 s | 96.6 s | 154.6 s | 154.1 s |
| `01d6b9f` PDF import | 254.7 s | 178.6 s | 250.5 s | 137.1 s |
| `4c88cbd` profiled PDF colors | 169.3 s | 138.4 s | 150.1 s | 140.4 s |

Every selected check passed in both configurations. The vector and raster
creation examples returned identical JSON in each pair. On the final change,
the Windows debug-symbol file went from 364.6 MB to 155.3 MB and the Linux
debug executable from 383.6 MB to 176.3 MB. The six timings per host are
single observations under normal development load. A cold build or a
different selection can still exceed the routine budget.

The native import capacity test decodes a 3072 × 3072 RGBA16 PNG and checks all
72 MiB of native samples. PNG rows that already carry alpha now copy 8-bit
samples directly or swap the byte order of 16-bit samples in pairs. In three
paired runs of the debug CLI per host, median import time fell from 10.06 to
5.88 seconds on Windows and from 8.27 to 5.10 seconds on Linux under WSL2.
All six pairs produced the same tile manifest and passed the byte checks.

After changing `docs/features.json`, run `python tools/update_report.py` before
verification. The dedicated `test_implementation_registry` module checks the
compiled registry, evidence references and generated report together.
Its source inventory also binds cached results to the evidence-test files, so
renamed or removed test functions cannot leave a stale registry pass.

After changing centralized resource constants, run `python tools/update_limits.py`.
The generated [limit reference](LIMITS.md) is checked against compiled Rust values
and the selected discovery/admission contracts in `test_resource_limits`.
Changes to this embedded reference invalidate Cargo checks as well as its Python
consumers; ordinary unrelated Markdown still preserves identical engine passes.

Do not separately repeat formatting, Clippy, build and full Rust tests after the verifier has already covered them on unchanged inputs. It owns those stages. Use targeted checks after a small correction; rerun broad checks only for new relevant changes, failures or unresolved concerns. Do not run thorough acceptance for each intermediate edit.

## Budget, execution and results

When a quick run selects Python tests and has at least two workers, the
tests can start as soon as the guarded, formatted build is available. If
Clippy needs to run, it takes one worker while the tests use the copied
executable. A test can report a pass even if Clippy later fails or reaches
the deadline. The overall result still requires both, and an identical
retry uses the completed passes. Single-worker, Rust test and thorough
runs keep Clippy before the test stage.

Quick mode has a **180-second total check budget**, including Cargo stages. `--budget SECONDS` explicitly changes it. When the budget ends, owned running process trees stop and checks remain pending. Shutdown, source-identity checks and report writing add a small amount of bookkeeping after the deadline. A fresh build or a broad engine change can require more work than one quick window; this is reported, never silently waived. Rerun to resume already completed stages, narrow the selection for immediate feedback, or use thorough acceptance at the milestone.

A check left pending before launch preserves any earlier pass for its original
inputs. Returning to those exact inputs can reuse the pass. Changed inputs still
need a successful run, and the current report lists every pending check.

The default selects all checks without an identical valid pass. Quick verification uses six workers on Windows hosts with at least 12 logical CPUs. Other hosts and thorough runs use up to four. The Rust test stage occupies one worker. Quick runs schedule previously failing checks first and directly edited test modules next. When a local coverage measurement exists, the default run then schedules modules that exercised a changed Rust function. Within each group, the longest checks start first. Thorough runs start the longest checks first across the full suite. `--jobs 1` is serial and the explicit maximum is eight. When several checks need to run, the scheduler adds a 10% reserve to each saved duration. If only one check needs to run after identical-pass reuse or explicit selection, it can start when its saved duration fits the remaining time. The worker still stops at the deadline and reports unfinished work as pending. Unknown durations still run under the hard deadline. Deferred and failing checks retain useful timing history; a new completed pass refreshes it. Estimates guide scheduling only and never count as passes. Use a narrower selection for feedback, `--force` to remeasure a stale estimate under the same deadline, or `--thorough` for full acceptance without duration deferral.

To measure Rust coverage for a checkout, install the pinned compiler's optional
tools with `rustup component add llvm-tools-preview`. Run
`python tools/verify.py --measure-impact` once, or add
`--only test_pdf_import,test_publication_receipts` to measure selected modules.
On WSL, use the same options with `python tools/verify_wsl.py` after installing
the component in the distribution. Collection builds a separate instrumented
executable and runs the selected fixtures outside the quick budget. A successful
collection replaces that checkout's previous measurements. The next default
quick run compares edits with the measured source and prints the names of
modules that exercised those functions. The JSON report also gives the matched
source paths. Unmeasured checks keep their ordinary execution and cache rules.
Use `--thorough` for full acceptance on the current build.

In a scheduling test, a private copy of the native vector importer added one
pixel to the height of an eight-point canvas. Eight measured modules covered
185 Rust files on each host. Three workers ran all eight modules on the same
already-built executable, alternating the two schedules in reverse order for
the second pair. The existing geometry check caught the wrong height every
time. With duration ordering, it reported the failure after 78.6 and 78.9
seconds on Windows, and 26.0 and 30.3 seconds on WSL Linux. With coverage
ordering, it reported after 9.4 and 9.3 seconds on Windows, and 1.3 and 2.3
seconds on Linux. These timings start after compilation. A preliminary Linux
batch also reported a busy publication receipt during simultaneous writes.

The CLI is copied to an owned run directory so Python fixtures do not lock the developer's executable. Rust tests use Cargo's ordinary target directory. Changes to the original executable during a run invalidate acceptance. The owned CLI copy is removed after the run; if Windows retains a file lock, the report records its retained path without discarding completed test results.

On Windows, a waiting launcher joins an owned kill-on-close Job Object before it can start the command. The job contains its descendants, including persistent fixture workers; closing it stops only that tree on timeout or completion. Cleanup pins handles to current job members, rechecks their membership, terminates the owned job, and waits for both zero active processes and those process handles within the existing three-second shutdown bound. This prevents temporary-folder cleanup from racing terminated descendants that still hold their working directories. Enumeration/query/wait failures keep memory evidence explicitly unavailable. [Windows process termination is asynchronous](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-terminateprocess). On POSIX the verifier signals its process group and waits for it to finish before returning captured output. On Linux and macOS, terminated members awaiting reaping count as finished. On macOS the verifier checks process states when the group still exists or the signal probe returns a permission error. A group that stays active beyond the three-second cleanup deadline fails the check.

| Exit | Meaning |
| --- | --- |
| 0 | Every selected check passed or reused an identical pass |
| 1 | A check/harness failed or inputs changed during execution |
| 2 | Checks remain pending because of the quick budget/prerequisites |

When a prerequisite such as the Rust build fails during a focused check,
`--last-failed` retries it and runs the selected tests it blocked. The report
lists those tests under `blocked_tests` on the failed prerequisite.

A dotted `--only` selector runs one discovered Python test method. Its report
records the method name, timing and any platform skip. The full module stays
outside the scope of that run. A failed method enters `--last-failed` and
invalidates an earlier passing module result. A fresh passing module can
resolve a previous method failure while preserving its original log. WSL
accepts the same selectors.

The verifier removes Codex's per-command `CODEX_TOOL_CALL_ID` before discovery
and subprocess launch. This lets unchanged checks reuse a pass across separate
shell commands. Toolchain versions, source inputs and the remaining environment
continue to participate in cache validation.

Invalid arguments also use the standard argument-parser exit 2 with an explicit diagnostic. A successful `--only`/`--rust` run proves only its listed scope. A quick run, even when every check is covered, is development feedback and does not award engine points or claim current full acceptance. No-match Rust filters and missing/incorrect Python test counts fail instead of reporting green.

`--thorough` always runs the complete suite, including formatting, locked build, all-target Clippy with warnings denied, Rust tests, every discovered Python module and the candidate material guard. It ignores cached passes and has no quick deadline. Selection/cache/budget overrides cannot be combined with it. It does not replace the separate release workload, model-driven benchmark, recovery or platform evidence required for the claims being made.

A fresh, unchanged unfiltered Rust pass retires older failed Rust selectors from
the failed-check retry queue. Their history status becomes `superseded`, with
the original failure/log and the covering Rust pass retained; it never becomes
a reusable filtered pass. Reports list `superseded_rust_filters`. Failed,
deferred, reused or partial Rust checks cannot retire failures, and an explicitly
selected filter must still pass independently in that run. A no-match filter
still fails rather than counting zero tests as a pass.

## Exact-input reuse

Local state and logs live under the checkout's Git directory in `inkbolt-verify/`; they are not published. A per-checkout OS lock prevents overlapping verifiers. Reports contain per-stage commands, timings, test counts, statuses, log paths, source/environment/executable fingerprints and explicit outside-scope and pending lists. `--report EXTERNAL_PATH` also retains a report externally. Only a successful unchanged thorough run sets `complete_suite: true`; no progress/feature registry is updated automatically.

Pass reuse binds to raw candidate bytes, local Python import closures and referenced fixture files, verifier implementation, toolchain versions, Python/platform identity, the environment digest, checkout path and the executable hash for CLI tests. Environment values are hashed, not written to reports. Added/deleted files participate in invalidation. Literal file-based imports bind the referenced local module; glob patterns bind matching candidate files across every directory. Unresolved dynamic imports/patterns, complete repository enumeration and unparseable Python conservatively depend on the entire candidate. Unclassified non-Markdown inputs invalidate engine checks. A failure invalidates the old pass; a later timeout cannot hide an unresolved failure. Changes observed between initial and final identities discard the run's reusable results.

Every Rust source change conservatively invalidates the full Rust stage and all Python engine checks. There is no claim that an unmeasured function-level impact map can prove other fixtures irrelevant. For a small engine edit use the relevant `--rust` and `--only` selectors, then complete broad acceptance at the milestone. Python/helper-only edits automatically invalidate dependent modules through their transitive imports. Ordinary unrelated Markdown edits keep engine passes, except for fixtures that read those files or enumerate the repository. For example, a README edit reruns benchmark capture checks that inventory the checkout. The independent typography and layout-variant checks can reuse their previous passes. Editing the corresponding judge or engine invalidates those passes. `--force` is available when investigating external conditions the fingerprint cannot observe.

Changing a runnable JSON or Python example, or a hosted CI workflow, runs
the Cargo checks and the Python fixtures that read that file or inventory
the checkout. A fixture that selects a filename from the examples or workflows
directory depends on the directory's contents. If Cargo embeds the edited
example, the rebuilt executable changes and all CLI fixtures run again.
`--list` marks potential reuse as conditional while a rebuild is pending.

A Windows and WSL trial selected the handoff example and two unrelated checks.
Breaking the example produced its expected failure in 43 and 24 seconds,
respectively. Both hosts reused the two unrelated passes. After repair,
`--last-failed` passed in 25 and 18 seconds. Changing the embedded snapshot
example rebuilt the executable and reran all three checks in 88 and 82 seconds.

For focused checks, the verifier indexes repository file names once and reads
only the Python modules reachable from the selected tests when calculating
fingerprints. A dynamic dependency still binds the check to every repository
input. A test selected alone gets the same fingerprint as in a full run.

Keep shared test helpers separate from repository-wide checks. The generated
report check lives outside the commonly imported PNG/CLI helper module. Shared
workloads, native-sample oracles and process accounting live in
`tools/workload_cases.py`; complete candidate inventory and release orchestration
remain in `tools/measure_workloads.py`. Helper consumers therefore do not inherit
the measurement driver's repository inventory dependency. Driver entry points
remain compatible and still bind release evidence to the complete candidate.

Generated-workspace file comparisons use `tests/external_workspace.py`, which
rejects the checkout, its descendants and ancestors, and files resolving into
the checkout. It does not traverse directory links. This keeps temporary output
inventories distinct from source-file dependencies without changing the verifier's
conservative import, wildcard or unknown-input rules. Tests that actually inspect
the repository or record its complete identity still rerun when those inputs
change. A regression check exercises these boundaries against the real checkout,
including shared-helper edits and universal Rust-change invalidation.
Inventory results retain the caller's path spelling after checking resolved
locations, so relative paths remain valid through Windows short names or Unix
directory aliases.

The candidate material guard always runs and is never cached. The staged guard reads actual indexed blobs in bounded Git batches, preserving path/type/size/encoding/private-content and forced-ignore checks. It does not substitute working-copy bytes, waive the private policy or bypass the commit hook.

An explicit `--public` selects the same structural checks without reading the
private pattern policy, for public clones and CI. Public reports identify
`repository_guard.mode:"public_structural"` and
`repository_guard.private_policy:"not_evaluated"`. Quick budgets, check selection
and identical-pass rules are unchanged. Default verification still requires the
private guard even after a successful public run; the guard itself is never
reused. `check_repo.py --public` cannot combine with `--staged`, and the WSL
development wrapper rejects public mode. Nothing switches modes based on CI
environment variables or a missing policy. CI activation remains a separate
owner-approved step in [FIX_PLAN.md](../FIX_PLAN.md).

Console failure excerpts preserve the selected output encoding and escape characters it cannot represent. Raw per-check logs remain UTF-8. A failing test with Unicode output still produces its failure report and retry state; `--last-failed` reruns that check normally.

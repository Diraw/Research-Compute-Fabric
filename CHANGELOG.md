# Changelog

All notable changes to Research Compute Fabric are documented here.
This project follows a pre-1.0 versioning scheme: minor versions may change
behavior, and every entry states the verification boundary.

## [Unreleased]

### Reliability and reproducibility

- Fix false strict-input replacement errors on Windows when path and handle
  timestamps differ. Keep independent change checks before and after hashing.
- Bind local cancellation to the owning supervisor. Legacy jobs without an
  instance token require manual verification. Invalid exit markers stay unknown.
- Bind GPU memory, leases and CUDA selection to the same device. Reject
  ambiguous indices and UUIDs. Use full NVIDIA UUIDs when available.
- Persist steady-state observations and initial scheduler reasons. Run CLI
  and MCP background environment applies in one-shot detached workers.
- Add opt-in `reproducibility = "strict"` for clean Git, environment fingerprints
  and per-file input SHA-256. Standard mode retains the listing digest.
- Exercise multi-client lease contention and outage recovery. Group Windows
  Bash fixtures on one xdist worker and assert Slurm log and queue evidence.

### Changed

- Scope `rcf report` to a standalone HTML file for saved RCF-managed local,
  SSH and Slurm runs. Project and time filters, failure categories and trends,
  and per-project statistics use the managed run records. `rcf mcp tools` and
  the MCP server list the 33 managed tools documented in `docs/agent-guide.md`.

### Added

- Opt-in lab-hpc gpu1 single-GPU guard for CLI and MCP plans. Choose two bounded
  Slurm candidates or one UUID-verified allocation. One run tracks all IDs,
  arbitration, cancellation, accounting and verified fetch receipts.
  See [operator guide](docs/gpu1-guard.md) and [verification status](docs/status.md).

### Fixed

- POSIX disk probes use the C locale and validate disk rows before reporting
  available space. Translated headers and incomplete rows no longer produce
  a false zero-space warning. Real zero-space rows still trigger a warning.
- Linux environment planning and pre-apply inspection can now check managed
  prefixes under search-only directories (such as a shared home root with mode
  0711) without requiring directory-list permission. The guard uses `O_PATH`
  where available, still requires search permission, and keeps no-follow,
  inode and ownership checks. Other platforms retain their existing behavior.
  Verified by non-root Linux and Windows regression tests. A read-only Slurm
  environment plan returned `create` with no blockers.
- Linux project push now pins directory handles with `O_PATH` where supported,
  retaining `O_DIRECTORY`, `O_NOFOLLOW` and explicit directory verification.
  Search-only ancestors (such as shared home roots with mode 0711) no longer
  need directory-list permission for extraction into a user's writable tree.
  Platforms without `O_PATH` keep the strict read-only fallback; Windows is
  unchanged. Permission failures are reported separately from invalid/link
  failures. Archive validation, fd-relative writes and replacement guards remain.
  Verification boundary: scoped Windows tests and non-root Linux extraction
  counterexamples passed; the reloaded MCP completed a verified single-file
  push and the isolated benchmark code/data push through a real search-only HPC
  ancestor. See `docs/status.md` for the unrelated full-suite limitation.
- A bare version constraint now names a series instead of a point release:
  `python_version = "3.12"` accepts 3.12.16 while an explicit `==3.12` stays
  exact. `==`/`!=` also accept the PEP 440 trailing form (`==3.12.*`); ordering
  operators reject it. Previously a bare spec silently became `==`, so a healthy
  3.12.16 environment was reported as a `python_version` failure and blocked run
  submission. Verification boundary: the version matrix and an environment
  inspection test with a 3.12.16 probe pass; no remote node was re-probed.
- `compute_apply_environment` now starts a tracked background job and returns its
  `apply_id` immediately. A conda/pip step can run for minutes while an MCP
  client's tool-call timeout (the local Profer bridge uses 60 s) is much shorter;
  the old synchronous tool call was abandoned while the node kept installing.
  The job row is written before the worker starts, records each completed step,
  heartbeats while alive, and is marked `stale_apply` if its control process
  disappears. Unauthorised or blocked plans still fail in the call itself.
  Verification boundary: offline service/MCP/CLI tests with a fake installer;
  no live MCP client call was repeated in this round.
- GPU schedulability on SSH nodes no longer treats every compute context as an
  exclusive job. `nvidia-smi pmon` context types and a display-process allowlist
  distinguish GNOME remote desktop, Xorg and similar session daemons from
  research workloads. Display-only use at or below 10% of VRAM is `available`
  with an advisory; larger display use is `unknown` and needs `gpu_memory_gb` to
  prove the request fits; any real compute process still yields `occupied`.
  Verification boundary: parser and scheduling tests pass, and a live ws-ubuntu
  probe (RTX 4090, 392 MB gnome-remote-desktop, 23 GB free) now reports gpu0
  available instead of occupied.
- Push no longer leaves its remote staging archive behind when an upload or
  extraction fails, and the next push reclaims `.rcf-push-*.tar.gz` files older
  than 24 hours in `~/.rcf-tmp`. Only RCF's own staging name inside that
  directory is considered; successful pushes and concurrent transfers are
  unchanged. Verification boundary: focused fake-transport tests cover
  extraction failure, transfer failure and the age-bounded sweep; existing push
  tests pass.
- Environment install steps now direct pip, uv and conda caches to RCF's own
  cache root (`~/.rcf-tmp/cache` on a node, `<RCF_HOME>/cache` on the controller)
  instead of the user's global `~/.cache`. Only RCF-spawned mutation steps get
  these variables; user shells and manual installs keep their normal locations,
  and a cache directory that is a symlink is refused rather than followed.
  Verification boundary: cache-path, dry-run, age/size and symlink tests pass.
  A disposable live venv on an SSH workstation installed through RCF with its
  pip cache under the RCF root, while `~/.cache/pip` and `~/.cache/uv` stayed
  absent; `rcf cache prune` removed the 9 probe files, and the probe
  environment/config were removed afterwards.
- Release acceptance now expects 33 MCP tools, matching `TOOL_SPECS`. The
  release check had stayed at 31 after the environment-apply status tools were
  added, so every CI matrix job failed at the artifact gate even when tests and
  lint passed. README, architecture and agent-guide counts are updated too.
  Verification boundary: `tools/release_check.py` returns `ok` locally, and the
  full CI unit command passes locally.

### Added

- `compute_get_environment_apply` / `compute_list_environment_applies` and
  `rcf env apply-status` / `rcf env applies`: inspect one tracked environment
  apply or recent jobs without touching the node. `rcf env apply --background`
  uses the same job path as MCP; the default CLI call still waits synchronously.
- The report answers "when" as well as "what": a `When each kind appeared` matrix
  counts failures per kind per day, switching to weeks when the window exceeds two
  weeks. Each column carries how many runs finished in that bucket, so a cell reads
  against its denominator. Beyond twelve buckets the older history folds into one
  `earlier` column instead of disappearing, and the note says what it covers.
- `rcf cache prune --node NODE` (CLI-only): previews by default and deletes only
  files under RCF's own install-cache root with `--yes`. Supports
  `--older-than` and `--max-size`, selects oldest files until the size target is
  met, re-checks size/mtime before unlinking, and refuses a symlinked cache
  root. It refuses to delete while a live environment apply is running on the
  node.
  Verification boundary: dry-run/apply, size-rule and symlink tests pass; live
  dry-runs on both configured remote nodes return an empty/missing cache without
  deleting anything.
- `rcf node audit-home NODE` (CLI-only, read-only): walks the parts of a node's
  home that are outside RCF's work root, managed environment roots and
  registered project/environment paths, and reports loose root files,
  regenerable caches, `__pycache__`/`*.pyc`, unregistered env trees, RCF temp
  files and the largest unmanaged trees. It prunes registered roots and
  `miniforge3`/`miniconda3`/`anaconda3`, never deletes or adopts, and is bounded
  by `--max-entries`/`--max-seconds`. Verification boundary: the same embedded
  script is executed locally against a fixture tree; live read-only runs on
  ws-ubuntu and lab-hpc completed in about 1 s and 29 s. It is not exposed as an
  MCP tool and cannot mutate storage.
- `rcf storage guards` and `rcf storage unguard <guard>... --yes`: a guard has no
  expiry, so an interrupted fetch or cleanup keeps its roots locked forever. These
  show what is holding them and release it deliberately, with the guard's own
  evidence written to the audit log.
- `rcf run manifest <run_id> [--out file.json]`: a stable JSON record of one run —
  command, parameters, git commit, environment fingerprint, input digest, and the
  output files with their sha256. The output listing is read live; when it cannot be
  read the document records the error instead of an empty list, which would read as
  "this run produced nothing". `--no-hashes` skips content hashing.
- `rcf run diff <a> <b> [--artifacts]`: compares two runs by parameter, provenance,
  outcome, command and (opt-in) outputs. The command is compared by argv, not by the
  stored preview, because the preview carries the run id and would make every pair
  look different. Artifact comparison hashes both sides: two files of equal size and
  different content are `changed`, never `same`.
- `rcf run sweep -p PROJECT --grid seed=1,2,3 [--grid mode=fast,slow]`: plan every
  combination of a parameter grid, then submit them as one sweep. The whole grid is
  planned before the first submission, so one impossible point refuses the request
  instead of half-running it. `--param` supplies the values that stay fixed, a grid
  above 200 combinations is refused, and without `--yes` nothing is submitted.
- Runs carry a `sweep_id`, so `rcf run list --sweep <id>` returns exactly the
  combinations of one request, and `run status` shows which sweep a run belongs to.
- `rcf report [--out report.html] [--project P] [--since 7d] [--limit N]` writes
  one self-contained HTML page: what is still open, failures grouped by kind with
  the evidence that produced each verdict, per-project success and duration, and
  the failed runs themselves. No server, no JavaScript, no external asset, so the
  file survives being copied to a machine that cannot reach anything.
  Two rules carry over from the CLI: a state that was not re-observed is labelled
  `unverified <age>` rather than shown as healthy, and a failure with no recorded
  kind is shown as `unknown` rather than left blank.

- `rcf run reconcile --older-than-minutes 30 --limit 20` re-probes runs whose
  state claim has gone stale and reports what changed. Nothing polls in the
  background by design; this is the bounded "someone asks" that was missing, and
  it is CLI-only so the MCP surface stays at 31 tools. `rcf run list --stale`
  filters the same set for inspection.
- A failure with no matching pattern now records a diagnosis instead of nothing:
  the exit code plus the last non-empty log line, labelled `no known failure
  pattern`. Before this, every exit-2 failure in the database had a null
  diagnosis while the answer sat in the last line of its log.
- `partition_time_limit`: the planner now compares the requested walltime with the
  target partition's `MaxTime` (`sinfo %l`) and fails the plan instead of letting
  `sbatch` reject the job after it is queued. `infinite` and `PARTITION_LIMIT` are
  treated as "no bound" and produce no check at all.
- `parse_slurm_time_limit_minutes` in `resources/parsers.py`: pure parser for every
  shape Slurm echoes back (`MM`, `MM:SS`, `HH:MM:SS`, `D-HH`, `D-HH:MM`,
  `D-HH:MM:SS`), returning `None` for the unbounded markers.
- `compute_get_run` / `rcf run status` now expose the latest structured
  `diagnosis` at the top level, so a caller can answer "why did it fail?"
  without scanning the event list first.
- Observation truth fields on every run payload: `state_observed_at`,
  `observed_age_seconds`, `stale` and `stale_after_seconds`. A failed probe
  keeps the last known state but no longer makes it look fresh.
- `observe_recovered` event and error clearing when a later probe succeeds.
- MCP `compute_plan_environment` / `compute_apply_environment` for the
  two-stage environment install path.
- `rcf --version` as a global flag (the `rcf version` command remains).

### Changed

- Plan-time `cpu_capacity` and `memory_capacity` on a Slurm node now use the
  target partition's per-node `%c` / `%m` instead of the login node's snapshot.
  The old comparison was wrong in both directions on a real cluster: 64 cores on
  a 64-core partition was rejected because the login node had 32, while 300 GB
  was accepted because the login node had 480 GB free and the compute nodes have
  251 GB. When `sinfo` reports no per-node figure, the login-node fallback now
  warns and says so instead of blocking.
- A run submitted with `command_override` is no longer marked
  `contract_violation` when its output directory is empty. The plan already
  warns that an override hides artifact location; the run now records
  `output_contract_unchecked` instead of a false violation.
- `output_contract = "none"` records `output_contract_unmanaged` once, making
  "nothing to check" distinguishable from "checked and empty".
- `docs/roadmap.md` is now ordered by evidence: real-path verification first,
  reproducibility second, and queue/Web/multi-user explicitly deferred.
- `rcf fetch` refuses a destination that overlaps another run's result, work or
  run directory. Runs are compared by physical endpoint (two local aliases are
  one filesystem), and the host's case rules apply (case-insensitive on macOS,
  including UNC paths on Windows).
- Storage cleanup proves a retained copy through the file's registered owner,
  not the run requested for cleanup. A shared output root registered under a
  later run no longer stays permanently blocked.

### Fixed

- A blocked root now says who holds it: `fetch of run_... still holds these roots`
  plus the exact `rcf storage unguard <id> --yes` that frees it. "storage roots
  already guarded" left the user with a dead end and no next step.
- An interrupted transfer is reported as one: a killed scp shows up as exit
  `0xFFFFFFFF`, which was printed as `exit code 4294967295` with the hint "check that
  scp exists locally". It now reads `copying from 'lab-hpc' was interrupted (scp exit
  -1); nothing partial was kept here`, and says to retry.
- A fetch that dies before its cleanup no longer leaves garbage: the next fetch of
  the same run reclaims `.rcf-fetch-*.tar.gz` from the run directory (269 MB in the
  measured case) and removes its own stale temporary download directories.
- A command whose executable is a Windows path is refused at plan time for
  Slurm and SSH nodes. Git Bash rewrites `/public/x` into
  `C:/Program Files/Git/public/x` before RCF sees the argument, and shlex then
  splits that at the space, so the job died with `line 36: C:/Program: No such
  file or directory`. The error now names the rewritten path, recovers the
  intended one, and points at `MSYS_NO_PATHCONV=1`; a rewritten path anywhere
  else in the command becomes a `command_path` warning instead of a failure.
  Local nodes are unaffected: they run argv directly.
- A cancelled Slurm run no longer records `exit code 0`. `sacct` reports `0:0`
  for the allocation row of every cancelled job, so the old code could not tell a
  cancelled run from a clean finish. The exit code now comes from the `.batch`
  step when that row already exists (143 for SIGTERM); when it has not landed yet,
  the run records no exit code at all. Verified on lab-hpc 2026-11-07 with a
  RUNNING cancel and a PENDING cancel.
- The failure diagnosis is written after the state event, so the trail reads
  cause after effect and a diagnosis error can no longer cost the transition
  that was already persisted.
- SSH exit 255 keeps the SSH client's stderr in the error detail instead of
  collapsing it into a generic transport failure.
- Fetching a run into its own output/work root reports the real overlap before
  guard acquisition, instead of the opaque "storage roots already guarded".
- The destination guard uses the fail-closed run index: above 20,000 runs the
  fetch is refused rather than silently checking only the newest rows.

### Security

- On POSIX, RCF-owned `state/` and `logs/` directories are created 0700 and the
  SQLite database and starter configuration files 0600. Windows ACLs are
  unchanged; a user-supplied `RCF_HOME` directory itself is never chmodded.

### Added

- `failure_kind` on every failed run: `domain` (the program finished and
  rejected the result), `environment`, `input` (a needed file is missing or
  lacks a field), `parameter`, `code`, or `unknown`. The
  scheduler only says "exit 2", which is the same code for a misspelled argument
  and for a solver that finished and said no; the split is derived from the log
  tail and the exit code, and `unknown` is written when nothing matches instead of
  guessing. `run list --kind` filters, `run status` shows a `verdict` line, and the
  diagnosis event carries `kind`.
- `rcf run classify` derives the kind for runs recorded before this existed, from
  the logs still on the nodes. It writes only that column: the state, exit code and
  timestamps are untouched, and the event is marked `retrospective: true` so a
  reader can tell a re-derived verdict from one recorded at failure time.
- `tests/unit/test_failure_classification.py`, including the log shapes that
  justify each rule (pretty-printed verdict JSON, glibc mismatch, argparse
  rejection, a failing pytest summary).

### Tests

- Added `tests/integration/test_long_run.py` and
  `assets/sleep_heartbeat.py`, gated by `RCF_IT_LONG=1` and at least one hour: it
  submits a heartbeat job, observes it once, stays deliberately silent longer than
  the staleness threshold, then asserts that the claim went stale while the job
  kept running, that one refresh recovers it, and that the lease is released only
  at the terminal state. Encodes the 2026-11-07 acceptance (66.3 minutes, job
  267670), but does not run by default.
- Added `tests/integration/assets/gpu_cuda_smoke.py` and `test_gpu_compute.py`: a
  driver-tier check that loads `libcuda.so.1` through `ctypes`, allocates 64 MiB
  and round-trips bytes inside a real Slurm allocation. No toolkit, no wheel, no
  kernel; verified on lab-hpc 2026-11-07 (RTX 3090, 0 mismatches).
- Added `tests/fixtures/slurm/squeue_pending.txt`, the first non-empty `squeue`
  sample: three 8-GPU jobs competing for a two-node partition, with a PENDING row
  and its `(Resources)` reason.
- Added `tests/unit/test_observation_truthfulness.py` covering freshness,
  error lifecycle, diagnosis surfacing, and SSH stderr preservation.
- Added contract tests for inputs manifest hand-off from plan to run and for
  concurrent GPU lease acquisition across two SQLite connections.
- The mutual replica-cleanup test seeds the legacy copy receipts directly,
  because fetch now refuses to create that layout; the "never delete both
  copies" fencing check is preserved. Added regressions for alias
  destinations, owner-keyed retained copies, macOS case rules, the
  reference-index limit, and POSIX file modes.
- The pilot e2e deadline is 5s instead of 2s so two interpreter startups cannot
  race the watchdog on a loaded machine; the kill, exit-code and preserved
  progress assertions are unchanged.
- CI runs the offline suite with xdist and isolates the wall-clock-sensitive
  runner and pilot deadline tests. On Windows the two steps take 85.56s +
  44.72s versus 335.95s serial (2026-11-06).

## [0.1.0] - 2026-10-31

Initial public candidate. Offline regression and simulated-host coverage only;
real-device results are not claimed by the version itself. See
`docs/status.md` for the exact verification boundary at a given commit.

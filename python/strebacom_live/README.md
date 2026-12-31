# Strebacom: implementation, attack suite and results

Code and data for "Strebacom: Blockless Stream Consensus with an Evidence-Driven Security Hedge".

| Folder | Contents | Run |
|---|---|---|
| `validator/` | Rust source: Strebacom validator, PBFT-style block baseline, load client | `cargo build --release` |
| `experiments/` | `attacks.py`: 53 pass/fail checks; `perf.py`: timed runs | `python3 attacks.py 10 attack_suite.csv`; `python3 perf.py delay out.csv` (also `size`, `geo`, `crash`, `sat`, `sat2`) |
| `studies/` | Emulated mode study, quorum bands, rolling-hash and clock tests | `python3 mode_study.py` and so on |
| `figures/` | Draws the result figures from `results/` | `python3 make_figures.py` |
| `results/` | Result files behind the tables and figures; `crash_traces/` has the latency of every payment | |
| `hotstuff/` | Runs a public HotStuff implementation under the same delays and load | see the comments in `hotstuff_bench.py` |
| `cloud/` | Seven-region Google Cloud run | see the comments in `gcp_run.sh` |

Linux or WSL is needed for the validator experiments. Python needs `cryptography`, `numpy`, `pandas`, `matplotlib`, `tabulate`.

## Which file supports which result
- Attack and fault suite: `attack_suite.csv`
- Latency against delay, validators, region: `perf_delay.csv`, `perf_size.csv`, `perf_geo.csv`
- Leader crash: `perf_crash.csv`, `crash_traces/`
- HotStuff comparison: `hotstuff_delay.csv`, `hotstuff_size.csv`, `hotstuff_geo.csv`, `hotstuff_crash.csv`, `crash_traces/crash_hotstuff_*.csv`; `hotstuff_control_runs.csv` repeats Strebacom and block runs on the same day
- Load: `perf_sat.csv`, `perf_sat2.csv`
- Seven cloud regions: `cloud_summary.csv` (one row per run; latencies in ms after a 2 s warm-up; client0 to client6 = US-East, US-West, Belgium, Sao Paulo, Tokyo, Singapore, Johannesburg)
- Mode study and quorum bands: `mode_study_summary.csv`, `safety_band_table.csv`
- Rolling hash (L5) and clock test (L4): `loophole_suite_results.md`

## Notes
- HotStuff is github.com/asonnino/hotstuff at commit 082d36d with `hotstuff/link_delay.patch` applied, which only adds link delays. A first set of size runs was discarded and repeated: a port conflict had kept one validator from starting in three runs. The bench now stops when a validator is missing.
- Except for the cloud run, one 2-core machine ran all validators and the client; link delays were emulated by the sender.
- The published numbers come from a build without the `--hosts` option, which was added afterwards for the cloud run.
- The evidence-rule fix was made after the Strebacom timing runs. It affects only the checking of equivocation proofs, which those runs do not produce. The attack suite ran on the fixed code.
- The block baseline was corrected (late client replies) and all of its timing runs were repeated.
- `cloud/gcp_run.sh` creates billable VMs and deletes them at the end. It was run on 31 December 2026 (48 runs, 285,392 payments, all certified). An earlier trial was discarded: uneven restarts left stale connections between validators, which stopped the block baseline in 4 of 7 client regions. The script now stops all validators before starting any and rejects incomplete runs. It needs a static Linux build named `node` beside it: `RUSTFLAGS="-C target-feature=+crt-static" cargo build --release --target x86_64-unknown-linux-gnu`, then copy `target/x86_64-unknown-linux-gnu/release/node` to `cloud/`.
- Validator keys are deterministic and control messages are unauthenticated. This is research code: do not expose it to the internet.

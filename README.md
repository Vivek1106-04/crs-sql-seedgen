# crs-sql-seedgen

An [OSS-CRS](https://github.com/ossf/oss-crs) bug-finding CRS that uses an LLM to write SQL seed inputs for SQL engine fuzz harnesses. It is a prototype, tested on the OSS-Fuzz `sqlite3` project.

Each round it picks a SQLite feature area (window functions, recursive CTEs, JSON, triggers, UPSERT and so on), asks the model for a batch of self-contained SQL scripts, and runs a libFuzzer merge of those scripts against the shared corpus. Only scripts that add coverage are kept and submitted as seeds, and areas whose scripts keep adding features get picked more often. Half the scripts get a random leading byte, which SQLite's `ossfuzz.c` harness reads as a selector for foreign keys and the output row limit.

It runs next to a fuzzer such as crs-libfuzzer and shares seeds with it through libCRS. Model calls go through the OSS-CRS LiteLLM proxy (`required_llms: gemini-flash`); the run phase never sees a provider key.

## Layout

- `oss-crs/crs.yaml`, `oss-crs/dockerfiles/`: CRS definition, builder and runner images
- `bin/compile_target`: standard OSS-Fuzz libFuzzer build
- `seedgen/seedgen.py`: the generator; `seedgen/test_seedgen.py`: unit tests (`python3 -m unittest` inside `seedgen/`)
- `experiments/`: the baseline vs ensemble comparison below

## Experiment

Same 6 cores in both arms on OSS-Fuzz `sqlite3`: libFuzzer alone on 6 cores (baseline) versus libFuzzer on 5 plus this generator on 1 (ensemble), 30 minutes per run, two trials per arm, arms alternated within each trial. Coverage is measured afterwards by merging every seed a run submitted into an empty corpus with one fixed harness binary (`experiments/measure.sh`).

| Arm | Features (t1 / t2) | Edges (t1 / t2) |
| --- | --- | --- |
| Baseline | 63,641 / 61,892 | 12,866 / 12,572 |
| Ensemble | 85,515 / 84,227 | 20,276 / 20,218 |

On average the ensemble reached about 35% more features and 59% more edges. Raw numbers are in `experiments/results.csv`.

Caveats:

- Two trials per arm on one machine (Colima on Apple Silicon, x86_64 under Rosetta). This is a first check, not a benchmark.
- Both arms use crs-libfuzzer with the fix from [Team-Atlanta/crs-libfuzzer#3](https://github.com/Team-Atlanta/crs-libfuzzer/pull/3). Without it the baseline starts with no seed corpus and no dictionary, and the gap looks like 15x.
- Ensemble trial 1 ran with an earlier build that crashed on a lone surrogate in model output about 29 minutes in, which ended that run a minute early. Trial 2 ran the fixed build for the full 30 minutes.
- In the ensemble, libFuzzer's own feature count stays well below the merged total, so the fuzzer is not picking up most generated seeds. I have not looked into why yet.

To reproduce: set the placeholders in `experiments/compose-*.yaml` and `experiments/litellm-gemini.yaml`, export `ROOT` (the directory holding `oss-crs` and `oss-fuzz`) and `VERTEX_TOKEN`, then run `RUN_PREFIX=fair experiments/run_experiment.sh` and `RUN_PREFIX=fair experiments/measure.sh`.

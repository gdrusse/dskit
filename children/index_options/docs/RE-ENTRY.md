# RE-ENTRY - index_options

Updated 2026-11-30 by Claude Opus 5.5 (MIO Julia chain: built, reviewed, merged to main). The volatility-zoo state below is carried over unchanged from the zoo wrap of the same day.

## Now

- **MIO chain, merged (main f95e956a, then the test-fix commit):** ADR-0333 (E/K scenario wealth programs with CVaR, Julia), ADR-0328 amendment 2 (launcher), ADR-0329 v2 (declaration grammar; `dskit.pipeline.formulation_build` writes the LaTeX and the Julia), ADR-0331 amendment 1, ADR-0332 (copula validation: strength and nominating screens, feasibility gate, confirmation ladder, centring check) and ADR-0334 addendum 1 (DskitChain solve-time kernels, the child's `mio_chain.py` with OptionBook, generic boundary writers `dskit/pipeline/libs/boundary_writer.py`, the combined document `docs/explanations/mio-forecast-to-scenarios.tex` reading the generated fragments, PDF rebuilt). Ten design units, each built by Opus and reviewed by two Sonnet lenses, then a two-lens whole-branch review: zero open Critical/Major.
- **Checks at merge:** DskitChain, DskitJuMP and DskitCopulas Julia tests pass; `formulation_build check examples/pipeline/formulation-chain-tiny.json` exits 0; `tests/pipeline` 0 failures after the test fixes (seal pins at the owner's 2024-01-01 cap, the formulation examples accounted for in the hash test, parquet reads manifests through the onboarding read seam).
- **Everything synthetic.** No chain run has touched real data; the 2020-2023 confirmation (ADR-0332 stage C) is weakened because those scores have been read once (owner point).
- **Volatility zoo (ADR-0335, merged earlier):** 25 cells on 2019, no cell passes G3; QLIKE leaders s1-i0-lc/la tied; HPO on QLIKE vs market° halted at the zoo wrap; quarterly retrain not run. Outputs `/mnt/d/volatility-zoo-20261129/`. Purpose: improve the volatility forecast, never twCRPS.

## Next (in order)

1. Owner: decide the zoo tests (below), then resume zoo HPO as the archived zoo note says (`docs/archive/re-entry/index_options.md`, top entry, Next 1-3).
2. MIO chain on real inputs: only after the owner names the window and confirms stage C's standing; the run configs are `configs/mio-chain*.json`, the launcher is ADR-0328 amendment 2's.
3. Minor backlog worth doing first: narrow `refit_copula!`'s ArgumentError catch to data-support errors; pin the scenario RNG stream in a test; run one committed test through the full solve path (real kernels, OptionBook, log_envelope); OptionBook should refuse quotes with no scenario values or bid > ask; tie the committed PDF to its .tex.

## Blocked / owner decisions

- **Zoo tests fail on main:** 5 tests in `test_volatility_zoo.py`/`test_volatility_zoo_tuner.py` hash `source_pins` under the deleted worktree `/home/russell/wt/fable-volatility-zoo-20261129`; the fit documents embed those absolute paths and hashes. Options: regenerate the pins from a stable root (moves the documents' identities) or make the tests skip when the root is gone.
- **`test_configs.py::test_exact_manifest_and_agent_parity`** has been failing for weeks (about 1,100 unlisted child files). Refresh the list or retire the test: owner's call.
- `tests/pipeline/test_uncertainty_set.py` end-to-end failed once under a 17-minute combined run and passed twice alone and in the full suite: likely load-sensitive.
- Two recorders still enabled at boot (from the zoo note); stopping them needs the owner's word.
- Full Minor backlog (about 35 items): `/home/russell/mnt/mio-ls-runs/projects/index_options/scratch/mio-julia-chain/handoff/workflow-3-result.json` (`units[].minor`, `finalMinor`); design: `design-r5-final.json` in the same directory.

## Read first

- ADR-0334 addendum 1, ADR-0332, ADR-0333 and ADR-0335 in `docs/architecture/decision-log.md`
- `docs/explanations/mio-forecast-to-scenarios.tex` (and its PDF) and the [locked Path](decisioning/path.csv)
- `julia/DskitChain/README.md`

## Do not

- Read anything dated 2024 or later, sealed data, or the locked quarterly forecasts and their scores. Impute a model input.
- Tune or rank on twCRPS. Use profit, prices or costs to select a forecast.
- Edit the generated LaTeX/Julia by hand: change the declaration and rerun `formulation_build`.
- Edit a Path row, the locked ticker list or Current Work; restart or stop a recorder without the owner's word.
- Run the child's tests without the worktree on `PYTHONPATH`: the shared venv's editable install points at another worktree.

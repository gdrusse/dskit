# RE-ENTRY - index_options

Updated 2026-11-30 by GPT-6 (options economic literature study; research-only). MIO and zoo status below is preserved from the preceding wrap; no empirical work ran in this study.

## Now

- **Economic research:** [Options edge beyond forecasting](research/strategy-economics/2026-12-01-options-edge.md), journal A1617-A1619; reviewed `1f6fd16c` (two lenses, zero Critical/Major; CVaR notation Minor corrected), 4 scoped docs checks passed. Compares risk compensation, relative value, execution and optimization. Five falsifiable study proposals; no demonstrated profit or new run authorization. Evidence through 2023; the report discloses and excludes accidental later-period exposure in an older project note.
- **MIO chain, merged (main f95e956a, then the test-fix commit):** ADR-0333 (E/K scenario wealth programs with CVaR, Julia), ADR-0328 amendment 2 (launcher), ADR-0329 v2 (declaration grammar; `dskit.pipeline.formulation_build` writes the LaTeX and the Julia), ADR-0331 amendment 1, ADR-0332 (copula validation: strength and nominating screens, feasibility gate, confirmation ladder, centring check) and ADR-0334 addendum 1 (DskitChain solve-time kernels, the child's `mio_chain.py` with OptionBook, generic boundary writers `dskit/pipeline/libs/boundary_writer.py`, the combined document `docs/explanations/mio-forecast-to-scenarios.tex` reading the generated fragments, PDF rebuilt). Ten design units, each built by Opus and reviewed by two Sonnet lenses, then a two-lens whole-branch review: zero open Critical/Major.
- **Checks at merge:** DskitChain, DskitJuMP and DskitCopulas Julia tests pass; `formulation_build check examples/pipeline/formulation-chain-tiny.json` exits 0; `tests/pipeline` 0 failures after the test fixes (seal pins at the owner's 2024-01-01 cap, the formulation examples accounted for in the hash test, parquet reads manifests through the onboarding read seam).
- **Everything synthetic.** No chain run has touched real data; the 2020-2023 confirmation (ADR-0332 stage C) is weakened because those scores have been read once (owner point).
- **Volatility zoo (ADR-0335, merged earlier):** 25 cells on 2019, no cell passes G3; QLIKE leaders s1-i0-lc/la tied; HPO on QLIKE vs market° halted at the zoo wrap; quarterly retrain not run. Outputs `/mnt/d/volatility-zoo-20261129/`. Purpose: improve the volatility forecast, never twCRPS.

## Next (in order)

1. Resume zoo HPO as the archived zoo note says (`docs/archive/re-entry/index_options.md`, section "Archived 2026-11-30: replaced by the MIO Julia chain wrap", Next 1-3).
2. MIO chain on real inputs: only after the owner names the window and confirms stage C's standing; the run configs are `configs/mio-chain*.json`, the launcher is ADR-0328 amendment 2's.
3. Minor backlog worth doing first: narrow `refit_copula!`'s ArgumentError catch to data-support errors; pin the scenario RNG stream in a test; run one committed test through the full solve path (real kernels, OptionBook, log_envelope); OptionBook should refuse quotes with no scenario values or bid > ask; tie the committed PDF to its .tex.

4. For the new economic direction, agree a separate small implementation-survival/optimizer-ablation protocol before any empirical work; forecast selection remains statistical-only.

## Blocked / owner decisions

- **Zoo source pins (owner, 2026-11-30: skip, retire):** the 5 zoo tests that regenerate documents now skip while `source_pins.root` (`/home/russell/wt/fable-volatility-zoo-20261129`, deleted) is missing (`zoo_source_root` fixture in `tests/conftest.py`); the child's exact file-manifest test is retired, the CLAUDE/AGENTS parity check kept.
- `tests/pipeline/test_uncertainty_set.py` end-to-end failed once under a 17-minute combined run and passed twice alone and in the full suite: likely load-sensitive.
- Two recorders still enabled at boot (from the zoo note); stopping them needs the owner's word.
- Full Minor backlog (about 35 items): `/home/russell/mnt/mio-ls-runs/projects/index_options/scratch/mio-julia-chain/handoff/workflow-3-result.json` (`units[].minor`, `finalMinor`); design: `design-r5-final.json` in the same directory.

## Read first

- [Economic mechanisms, optimization sketch and proposed study cards](research/strategy-economics/2026-12-01-options-edge.md)
- ADR-0334 addendum 1, ADR-0332, ADR-0333 and ADR-0335 in `docs/architecture/decision-log.md`
- `docs/explanations/mio-forecast-to-scenarios.tex` (and its PDF) and the [locked Path](decisioning/path.csv)
- `julia/DskitChain/README.md`

## Do not

- Read anything dated 2024 or later, sealed data, or the locked quarterly forecasts and their scores. Impute a model input.
- Tune or rank on twCRPS. Use profit, prices or costs to select a forecast.
- Edit the generated LaTeX/Julia by hand: change the declaration and rerun `formulation_build`.
- Edit a Path row, the locked ticker list or Current Work; restart or stop a recorder without the owner's word.
- Run the child's tests without the worktree on `PYTHONPATH`: the shared venv's editable install points at another worktree.

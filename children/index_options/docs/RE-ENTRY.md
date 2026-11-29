# RE-ENTRY - index_options

Updated 2026-11-29 by Claude Fable 5.2 (data corrections, model selection, tuning, quarterly retrains, MIO document).

## Now

- **Data.** Fifth panel, accepted: `/home/russell/data/index_options/derived/panel-quote-quality/v20261128` (32 stocks, 342,815 rows; market curve per ADR-0330 Amendments 2 to 5; no input filled). 166 to 32 names: the owner's 10 percent curve-coverage rule, HUM and VRTX under it on the corrected curve, GOOGL only.
- **Model.** 2019 zoo of 99 candidates: `fl21` (21-input pooled network) ranked first, +0.73% over the raw market curve (95% interval -1.28 to +2.75). Owner accepted it 29 November. Evidence: `/home/russell/data/index_options/runs/zoo-selection-2019/v20261128/`.
- **Tuned recipe** (2019; 135 trials, edge test, capacity grid, confirmation on fresh seeds, 0.34% better than untuned): fixed_loc, learning rate 2e-4, dropout 0.10, weight decay 0.05, hidden 64, encoder output 64, 5 epochs, seeds 11/29/47/53/71 pooled. Evidence: `/home/russell/data/index_options/runs/hpo-2019-fl21/v20261129/` (read `HANDOFF.md`).
- **Quarterly retrains, 2019Q4 to 2023Q4** (17 quarters, all structural checks clean): run folder `/home/russell/data/index_options/runs/quarterly-fl21-tuned/v20261129/`, forecasts and scores `/mnt/d/full-span-tails-20261128/quarterly-fl21-tuned/`. Tail-weighted CRPS gain, 2020 to 2023 pooled (188,018 forecasts): +0.77% over the raw market curve (-0.54 to +2.08), +2.20% over the historical baseline (+1.21 to +3.19). By year against the market curve: 2020 +2.63, 2021 +1.72, **2022 -2.99 (-5.13 to -0.86)**, 2023 +1.58. 2019Q4 is the tuned year, not evidence.
- **Code.** `quarterly_forecasts.structure` expects a forecast only for rows with every `complete_columns` input and still names a stock whose every row lacks one (commits da1581e5 and 79857e5f; review record in the session memo). Amendment 5's curve code (1d52b7ba) is merged with it. `tests/test_configs.py::test_exact_manifest_and_agent_parity` fails on this branch and on its base alike.
- **Document.** `docs/explanations/mio-forecast-to-scenarios.{tex,pdf}`: stages 1 to 11 in one notation, the tuned recipe in stage 3, the results table in the status section. Build pieces: `/mnt/d/Storage/exports/index_options/mio-forecast-to-scenarios/v20261129/`.
- **Copula.** Julia package `julia/DskitCopulas` on branch `codex/t-copula-20261127` (ADR-0331), reviewed, not merged here. Open finding: the sign rule assumes corrected PITs centred on 1/2 and nothing checks it.

## Next

1. Owner: rewrite A0008 (recipe) and A0009 (32 names) or revisit; the recipe is not locked until then.
2. Decide what the 2022 loss to the raw market curve means for the MIO (the goal is positive every quarter or beating a benchmark, in percent of capital); the forecast score alone does not answer it.
3. Save the tuning and quarterly run documents under `configs/` and register them in the journal (not done in this wrap).
4. Run the WSL image compaction from Windows as Administrator: `D:\compact-wsl-20261129.ps1`. C: had 3.1 GiB free on 29 November.
5. Repair the Kalshi order-book stream (corrupt `events.jsonl` line) before any recorder restarts.

## Blocked / owner decisions

- The run used two owner overrides of 29 November: the 32-name part of the locked ticker list (wrapper `qf_subset.py`) and C: under its 10 GiB reserve (outputs on D:). Neither changes a Path row or `configs/locked-ticker-list.json`.
- All recorders are off by the owner's word (two systemd user services stopped but enabled; six cron lines marked `#STOPPED-20261129`; original in `/home/russell/crontab.before-recorder-stop-20261129.txt`).
- Minor review backlog on the row check: report the rows dropped as incomplete; `fit_document` is read twice per call.
- The sealed quarters (2024 onward) were planned by the module but never run or read.

## Read first

- [Locked Path](decisioning/path.csv)
- [Session memo](memos/2026-11-24-mio-design-session.md)
- [The combined MIO document](explanations/mio-forecast-to-scenarios.pdf)
- `/home/russell/data/index_options/runs/hpo-2019-fl21/v20261129/HANDOFF.md`
- Decision log, ADR-0330 Amendments 1 to 5 and ADR-0331

## Do not

- Read anything dated 2024 or later, sealed data, or the earlier locked quarterly forecasts and their scores.
- Fill a model input, edit a Path row or the locked ticker list, or call the recipe locked before the owner rewrites A0008.
- Restart a recorder, delete data or lower a storage or memory reserve without the owner's word.
- Treat the 2020 to 2023 scores as untouched holdout for any further model choice: they have now been read once.

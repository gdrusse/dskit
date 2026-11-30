# RE-ENTRY - index_options

Updated 2026-11-29 (later) by Claude Fable 5.2 (what the tuned network's edge is made of; design of the volatility-correction zoo).

## Now

- **Next build is designed, nothing run:** [docs/plans/volatility-correction-zoo.md](plans/volatility-correction-zoo.md). Read it whole before anything else. Owner's ruling of 29 November: statistical predictability only (A0002), measured on what the MIO's trades depend on, one metric set at every stage, the zoo trained on the metric it is selected on.
- **Why.** The tuned `fl21` network is the market curve moved up: its +0.77% over the raw market curve (2020 to 2023, 95% interval -0.54 to +2.08) is a constant bullish lean (about 44% chance of a fall against the market's 50%; realized 45.8%). With centres matched: +0.03% (-0.76 to +0.82). 2022 is -2.99% because 55% of outcomes fell. No stock, horizon or timing skill; direction was not forecastable by anything tried. Variance too low (realized over forecast 1.30), far lower tail too thin (0.95% below z = -3, realized 2.04%), volatility ranking equal to the market's. It does beat the historical baseline (+2.20%, every year) and its coverage is right (49.5% and 79.3%). Record: session memo, both 29 November sections.
- **Recipe not locked.** The owner chose not to lock `fl21` and to run the targeted zoo instead. A0008 and A0009 are unchanged.
- **Data.** Fifth panel, accepted: `/home/russell/data/index_options/derived/panel-quote-quality/v20261128` (32 stocks, 342,815 rows, 2017 to 2023, no input filled).
- **Existing runs to reuse** (Stage 0 of the plan rescores them, no fit): 2019 zoo `/home/russell/data/index_options/runs/zoo-selection-2019/v20261128/` (27 models, generator `zoo.py`, ranking `evaluate_zoo.py`); tuning `/home/russell/data/index_options/runs/hpo-2019-fl21/v20261129/` (`bo.py`, `HANDOFF.md`); quarterly retrains `/home/russell/data/index_options/runs/quarterly-fl21-tuned/v20261129/` with forecasts and scores on `/mnt/d/full-span-tails-20261128/quarterly-fl21-tuned/` and the diagnostic scripts in its `analysis/` folder.
- **Code merged to main:** the quarterly row check (da1581e5, 79857e5f; both review lenses and the re-review clean) and Amendment 5's curve code (1d52b7ba). `tests/test_configs.py::test_exact_manifest_and_agent_parity` fails on main's lineage already.

## Next (in order)

1. Owner decisions of the plan's section 9: selection period (walk-forward 2020 to 2023 recommended, or 2019 only), the Path wording, the gate thresholds, the 32-name list. Ask as multiple choice; do not assume.
2. ADR for the two code pieces (the centre-neutral map as a grid-method kind; the metric scorer adding lower and upper wing split, variance level, QLIKE, the joint-regression weight, tail-rate table, month-block interval). Sweep first; write the ADR and wait for approval; then test-first.
3. Bring `zoo.py`, `evaluate_zoo.py` and `bo.py` under the repository (they exist only in run folders), and save and register the 29 November tuning and quarterly run documents under `configs/`.
4. Stage 0: rescore the existing forecasts on the new metric set. No fit. This is the first result to show the owner.
5. Stages 1 to 3 (25 input-by-loss fits, about 15 head-shape fits, controls and pools), then tuning, then quarterly promotion, each as the plan states and each through the storage and compute gates.

## Blocked / owner decisions

- **C: has 2.8 GiB free against a 10 GiB reserve.** No fit launches until the owner runs `D:\compact-wsl-20261129.ps1` as Administrator in Windows. Stage 0 and the code work do not need it.
- All recorders are off by the owner's word (two systemd user services stopped but enabled; six cron lines marked `#STOPPED-20261129`; original `/home/russell/crontab.before-recorder-stop-20261129.txt`). The Kalshi order-book stream has a corrupt `events.jsonl` line to repair before any restart.
- Stage 4 inputs: an earnings-date source after 2020 is not onboarded; VIX and VIX3M coverage of 2017 to 2023 is unchecked.
- Minor review backlog on the row check: report rows dropped as incomplete; `fit_document` read twice; a two-column observed-input test.
- Copula package `julia/DskitCopulas` (branch `codex/t-copula-20261127`, ADR-0331): reviewed, not merged here; its sign rule assumes PITs centred on one half, which the centre-neutral forecast now supplies by construction.

## Read first

- [The plan](plans/volatility-correction-zoo.md)
- [Locked Path](decisioning/path.csv): A0002 to A0005, A0007 to A0009
- [Session memo](memos/2026-11-24-mio-design-session.md), the two 29 November sections
- [The combined MIO document](explanations/mio-forecast-to-scenarios.pdf)

## Do not

- Read anything dated 2024 or later, sealed data, or the earlier locked quarterly forecasts and their scores. Vendor reads carry the date bound at the read call.
- Use profit, prices or costs to select or evaluate a forecast (A0002, restated by the owner on 29 November).
- Change a gate, the centre rule or the primary metric after seeing a candidate's results.
- Fill a model input, edit a Path row or the locked ticker list, or call any recipe locked before the owner rewrites A0008.
- Treat 2020 to 2023 as a test: it has been studied closely and, under the recommended periods, is the selection sample.
- Restart a recorder, delete data or lower a storage or memory reserve without the owner's word.

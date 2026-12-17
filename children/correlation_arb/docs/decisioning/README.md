# Decisioning

CSV is the store (`actions.csv`, `path.csv`). This README is **generated**
— do not edit it. Append a CSV row or run `python -m dskit.journal promote`.

## Process

Many things get tried. `actions.csv` is the full tape; the generated Actions
table shows its latest 10 entries. Path to Production is the owner-selected
linear chain (a subset of those IDs).

```
acquire  →  research  →  execute  →  production
 pull         finding      fit          live
```

1. **Acquire** — `python -m dskit.onboarding` `register-source` /
   `acquire --mode backfill|live` / `validate` / `certify` / `publish`.
   `watch` is one row per process, not per pull. **Automatic.**
2. **Research** — only
   `python -m dskit.journal research "TITLE" --topic T --name N --body-file <draft>`.
   Writes `docs/research/<topic>/<YYYY-MM-DD>-<name>.md` and the row
   together. Default name is `synthesis`. No markdown in the research
   root. Never write that folder by hand. Skills: `record-research`
   and `deep-research` (Cursor, Claude, OpenCode).
3. **Execute** — `python -m dskit.pipeline run|walkforward`.
   **Automatic** after RECORD. Walk-forward is one row, not per fold.
4. **Production** — wrap `live.main` in
   `dskit.journal.hooks.production`. One row per process, not per tick.

The ledger is CSV, not a database. **Database Location** is a pointer
to that action's artifacts (onboarding root, run dir, research file).
MLflow / the asset store hold their own records when used.

**Path to Production** is human-owner-only: only the owner may add or edit a
row, including **Current Work**. Agents and hooks never write it. Every row
has a short label, purpose, relevant evidence files (pipeline run, research
markdown, or other material evidence), and **LOCKED** (`Y` / `N`). Pytest
does not record. A child without `journal.json` refuses acquire / run / live.

## Actions (latest 10)

Display only: `actions.csv` remains the complete, append-only journal.

| ID | Category | Step | Execution Date | Relevant Inputs | Relevant Outputs | Database Location | Notes |
|---|---|---|---|---|---|---|---|
| A0001 | research | landscape/2026-10-07-correlation-arbitrage-survey | 2026-10-07T20:05:26+00:00 | Map correlation-based arbitrage and rank what survives retail costs | docs/research/landscape/2026-10-07-correlation-arbitrage-survey.md | docs/research/landscape/2026-10-07-correlation-arbitrage-survey.md |  |
| A0002 | research | landscape/2026-10-07-correlation-arbitrage-survey | 2026-10-07T20:05:45+00:00 | Correct cross-venue gap wording; flag unverified stat-arb Sharpe | docs/research/landscape/2026-10-07-correlation-arbitrage-survey.md | docs/research/landscape/2026-10-07-correlation-arbitrage-survey.md |  |
| A0003 | research | data-and-modeling/2026-10-07-inventory-data-and-dependence | 2026-10-07T20:52:47+00:00 | Inventory dskit, probe the data, choose dependence models | docs/research/data-and-modeling/2026-10-07-inventory-data-and-dependence.md | docs/research/data-and-modeling/2026-10-07-inventory-data-and-dependence.md |  |
| A0004 | research | data-and-modeling/2026-10-07-inventory-data-and-dependence | 2026-10-07T22:29:09+00:00 | Correct inventory after crypto merge; drop two false gaps; point to ADR-0256/0257 | docs/research/data-and-modeling/2026-10-07-inventory-data-and-dependence.md | docs/research/data-and-modeling/2026-10-07-inventory-data-and-dependence.md |  |
| A0005 | research | kalshi-index-kill-test/2026-12-16-prestatement-draft | 2026-12-16T14:38:55+00:00 | Kalshi daily S&P ranges against same-day SPXW: draft rules | docs/research/kalshi-index-kill-test/2026-12-16-prestatement-draft.md | docs/research/kalshi-index-kill-test/2026-12-16-prestatement-draft.md |  |
| A0006 | research | kalshi-index-kill-test/2026-12-16-results | 2026-12-16T15:28:26+00:00 | Kalshi daily S&P ranges against same-day SPXW: result, no lead | docs/research/kalshi-index-kill-test/2026-12-16-results.md | docs/research/kalshi-index-kill-test/2026-12-16-results.md |  |
| A0007 | research | kalshi-index-maker-test/2026-12-17T180625Z-waiting-orders | 2026-12-17T18:06:25+00:00 | Kalshi daily S&P contracts, waiting orders: rules and result, no lead | docs/research/kalshi-index-maker-test/2026-12-17T180625Z-waiting-orders.md | docs/research/kalshi-index-maker-test/2026-12-17T180625Z-waiting-orders.md |  |

## Path to Production

| ID | Label | Purpose | Relevant Files | LOCKED | Current Work (owner only) | Category | Step | Decision Criteria | DB Location |
|---|---|---|---|---|---|---|---|---|---|
| — | — | — | — | — | — | — | — | — | — |

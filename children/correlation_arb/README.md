# correlation_arb — a dskit child

## Abstract

**Question.** When two markets price the same or closely linked things, do they disagree by enough to profit
after costs?
**Approach.** Compare linked prices and trade only a gap larger than the fees. The first test compares
Kalshi contracts on where the S&P 500 closes today with the chance implied by S&P 500 options expiring today.
**Data.** Kalshi contracts and one-minute prices, and S&P 500 option quotes every half hour, May 2022 to
December 2023. Nothing dated 2024 or later may be read.
**Status.** Two tests have run and the idea is closed. Nothing else is authorized. No trading, paper or live.
**Finding so far.** No lead. Over 20 months the Kalshi rule returned +3.3% a month per dollar paid, too erratic to
tell from luck (p 0.63 against the 0.10 set beforehand). Offering a price and waiting did no better (+2.2%, p 0.55
against 0.05). Results: `docs/research/kalshi-index-kill-test/2026-12-16-results.md` and
`docs/research/kalshi-index-maker-test/2026-12-17T180625Z-waiting-orders.md`.

What the data looks like: [`docs/data-structures.md`](docs/data-structures.md). Plan:
`docs/plans/2026-10-07-implementation-plan.md`. The wider scope is pairs and factor-residual trading,
options dispersion, and event contracts hedged with liquid instruments. The dskit pieces are ADR-0256 (market
rows, decisions, quote state), ADR-0257 (digital bounds, curve, coherence) and ADR-0345 (named events).

A child consumes dskit, never modifies it: tier-3 code plus JSON configs
over the three seams — a connector (onboarding), registered node kinds
(pipeline), its own asset model (assets). The domain lives in `configs/`.

## Running a model, end to end

Every command runs from the child's own root and none references where
the child lives. Steps 2–4 get data in; step 5 models it.

```bash
python -m pytest tests -q                        # 0. the suite (works uninstalled)
pip install -e .                                 # 1. install, once

python -m dskit.onboarding init --root ./ob      # 2. the onboarding root
python -m dskit.onboarding register-source mysource --root ./ob \
    --catalog-source mysource-src \
    --connector correlation_arb.connectors:SampleConnector \
    --config @configs/source-sample.json --activate

# 3. pull history, then check it
python -m dskit.onboarding acquire --root ./ob \
    --source mysource --stream samples --mode backfill
python -m dskit.onboarding validate --root ./ob \
    --suite configs/suite-sample.json --snapshot <snapshot-vid>

# 4. OPTIONAL — governance only
python -m dskit.onboarding certify --root ./ob \
    --result <result-vid> --decision certified --by you
python -m dskit.onboarding publish --root ./ob \
    --dataset mydata --certification <cert-vid>

# 5. fit / score
python -m dskit.pipeline run configs/run-sample.json \
    --asof 2026-01-01 --adapter correlation_arb
# execute rows land in docs/decisioning/actions.csv automatically

python -m dskit.journal research "a question" --topic a-question  # 5b. research note
python -m dskit.journal promote A0001 --criteria empirical \
    --label baseline --purpose compare --relevant-files pipeline_runs/base --locked N  # owner only

# 6. OPTIONAL — a governed catalog
python -m dskit.assets init --store ./correlation_arb_store \
    --model configs/asset-model.json
```

Each command prints the `version_id` the next one wants.

**`--root` is on every onboarding command and defaults to
`./onboarding_root`.** Omit it after `init --root ./ob` and you register
into a second, empty root — the most common way this goes wrong.

**Steps 4 and 6 are not on the modelling path.** `acquire` writes
`observations/<source>/`, which the pipeline's data node reads back;
`publish` writes `published/<dataset>/`, read only by the assets
catalog. A run never waits on a certification.

**`--adapter correlation_arb` is just an import** — importing the package
registers its node kinds, which is what makes `correlation_arb-*` in the
document resolve.

**Going live:** register a SECOND source over the SAME connector class
with different knobs, then `acquire --mode live` on a cadence.
Checkpoints are keyed per (source, stream, mode), so the backfill and
live cursors never fight — two configs, never two classes.

**Walk-forward:** a document carrying a `walkforward` section runs with
`walkforward` in place of `run`.

Exit codes: `0` ran · `3` halted at a gate (a halt is a result) · `1`
error.

**Journal.** Every acquire / research / execute / production lands in
`docs/decisioning/`. Open that README for the process (it is generated
from CSV). Acquire and execute record themselves; research is
`python -m dskit.journal research`; production wraps `live.main`.
Path to production is owner `journal promote`.

**Memos.** Put durable implementation handoffs, completed-study evidence, and
operational caveats in `docs/memos/`. They are ordinary reviewed documents,
not ADRs and not journaled research. The skeleton keeps the folder present via
`.gitkeep`, so every copied child starts with it.

**Models.** Fitted artifacts that outlive a run directory — ML weights,
optimization solutions, serialized transforms — live in `models/`, gitignored:
reproducibility is the run document's identity hash, never a committed binary.
Run-scoped outputs stay in the run directory; a file belongs in `models/` only
when a later config or the serving loop must reload it by stable name.

**Plans.** Project-specific plan builds — the child's phased work plans and
closeout checklists — live in `docs/plans/`. The dskit repo's `docs/plans/` is
repo-level; this folder is the child's own, and it travels with graduation.

> The skeleton's sample data node is self-contained, so step 5 works
> before step 2. A real child's data node reads the store, so there the
> order is real.

**Worked instance:** `children/intraday_poc` is exactly this shape —
Alpaca bars (SIP for the backfill, IEX for the live pull), an LSTM per
symbol, and a forward loop that restores the trained artifacts and
trades paper.

> **Read it as a shape, not as a model of good code.** A 2026-08-27 audit
> found ~20 defects in it, six of them silent-wrong-behavior — including a
> live loop that re-implements its own training transform and has drifted
> from it. They are listed in the repo's `TODO.md`. Copy its *structure*;
> check `TODO.md` before copying any of its *code*.

## Serving it forward

A run that scored well is not yet a process. `configs/serve-sample.json`
declares one: which run to serve, where live rows enter it, which node keys
are the decision heads, and what must be true before anything is sent.

```bash
python -m dskit.pipeline run configs/run-sample.json --asof 2026-01-01 --adapter correlation_arb
# point serve-sample.json's serving.run_dir at the directory that wrote, then:
python -m dskit.production validate configs/serve-sample.json
python -m dskit.production plan     configs/serve-sample.json
python -m dskit.production serve    configs/serve-sample.json --once
```

The sample serves at **shadow**: it decides for real and sends nothing. That
is where every child starts, and promotion is a change to `rung` plus the
tier-3 seams the higher rungs require — never a flag.

Four templates are shipped fail-closed, and `tests/test_production.py` proves
they stay that way: `execution.py` (the venue), `accounting.py` (its books),
`approvals.py` (the trust root behind a maker-checker arm) and
`coordination.py` (a fenced lease). Each refuses until you implement it, so
copying this skeleton can never move money by accident.

`nodes.py` also shows the serving side of the node contract: `serving_effect`
answers the closed API the serving policy classifies every node with — the
source says `entry_read` because it is the one mutable read a tick may take,
the transform says `pure` — and `serving_contract` describes the source so a
tick can freeze and digest its rows. The default is `forbidden`, so a class
that stays silent can never appear in a served graph.

## Layout

```
_skeleton/
├── pyproject.toml         # dependencies = ["dskit"] — the only coupling
├── README.md / CLAUDE.md  # this file; agent orientation
├── correlation_arb/           # tier-3 code; import = registration
│   ├── __init__.py        # curated re-exports
│   ├── connectors.py      # onboarding seam: the vendor pull (four verbs)
│   ├── nodes.py           # pipeline seam: node kinds, default-deny params
│   ├── execution.py       # production seam: the venue executor (fail-closed)
│   ├── accounting.py      # production seam: live books (fail-closed)
│   ├── approvals.py       # production seam: the trust root (fail-closed)
│   └── coordination.py    # production seam: a fenced lease (fail-closed)
├── configs/               # the domain, as self-documenting JSON
│   ├── asset-model.json   # the child's catalog kinds
│   ├── source-sample.json # a connector config object
│   ├── suite-sample.json  # a validation suite
│   ├── run-sample.json    # a pipeline document
│   └── serve-sample.json  # a serve document — the run, served forward
├── models/                # fitted ML/optimization artifacts (gitignored)
│   ├── README.md          # what belongs here vs the run directory
│   ├── .gitignore         # artifacts are rebuilt, never committed
│   └── .gitkeep
├── docs/decisioning/      # generated grid (CSV store; ADR-0056)
│   ├── README.md          # GENERATED — do not edit
│   ├── actions.csv
│   └── path.csv
├── docs/explanations/     # child-specific tutorials and walkthroughs
│   └── README.md          # use record-explanation
├── docs/memos/            # durable implementation and operational handoffs
│   ├── README.md          # use memo
│   └── .gitkeep
├── docs/plans/            # project-specific plan builds
│   ├── README.md          # the child's own phased work plans
│   └── .gitkeep
├── docs/research/         # research agent markdown
│   ├── README.md          # use record-research
│   └── .gitkeep
├── journal.json           # walk-up marker for dskit.journal
└── tests/                 # green in-repo AND after graduation, uninstalled
    ├── conftest.py        # sys.path bootstrap (position-independent)
    ├── test_configs.py    # every config validates against its engine
    ├── test_connectors.py # four-verb contract + acquire→validate e2e
    ├── test_execution.py  # the venue executor's shape; the battery, one line away
    ├── test_nodes.py      # conformance suite + a document e2e
    └── test_production.py # the serve document validates; every template fail-closed
```

Graduation is a directory move — nothing here references its incubation
position (ADR-0021; see `children/README.md` in the dskit repo).

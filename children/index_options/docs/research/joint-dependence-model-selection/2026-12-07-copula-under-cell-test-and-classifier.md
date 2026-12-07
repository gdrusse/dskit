## Question

How should index_options build joint scenarios (the copula step) now that the procedure is the cell test (A0012) plus the in-the-money classifier (A0013), under the conditions of the run: 614 stocks, flagged cells that change each year, a Bernoulli probability per contract-day instead of a forecast CDF, yearly walk-forward on data from 2017, no imputed inputs, one desktop? Owner request of 2026-12-07. Research only: nothing was fitted, no bulk data read, nothing dated 2024 or later requested or read. No MIO is assumed (A0010 retired).

## Finding

**TL;DR.**

- **Define the copula over stocks, not cells or contracts.** One simulated expiry price per (stock, expiry date); every contract on it reads that price through its own strike. This is the only choice that gets payoffs right (how far in the money, puts against calls, strikes against each other) and it keeps the dimension at 614 whatever the cells do.
- **The classifier's probabilities are the marginal.** Across the strike ladder of one stock and expiry they are points on the distribution of the expiry price: a put's probability is the chance the price ends below its strike, a call's is the chance it ends above. Build each marginal curve from those points; then the scenarios reproduce the classifier's probabilities exactly and expected value and risk come from one model.
- **The copula sets breadth; the marginal sets depth.** Any copula only decides how many stocks sit in their tails together. How far a price falls is the marginal's tail, and beyond the outermost scored strike (distance 3) the classifier says nothing. That gap, not the copula family, is the largest risk for a short-wing book.
- **Primary design:** a rank template from block-resampled historical days, split into a few common factors plus each stock's own residual, mapped through the classifier marginals. No dependence parameter is estimated per pair; lower and upper tails may differ; all expiries read one path.
- **Fallback:** the existing Student t / Gaussian copula package (`julia/DskitCopulas`), unchanged, on (stock, days-to-expiry bucket) coordinates. Built and reviewed; symmetric tails; no path.
- **Limit that no design removes:** for scored year 2020 the training period holds two stress episodes (February 2018, late 2018). Ranking dependence families finer than "independent / not" will rest on about four episodes in 2020-2023.

## Conditions that shaped the answer (measured, small reads only)

- 343 of the 614 tested stocks carry an admission year after 2017 (`admission-years.csv` joined to `stocks-tested-admitted.csv`: 103 in 2018, 75 in 2019, 64 in 2020, 66 in 2021, 35 in 2022); their earlier sessions may not be used (A0009). The other 271 have no admission row and are taken as usable from the start of the data. The return panel is therefore ragged: a method that needs every stock on every drawn day loses most of its history.
- The pooled 2017-2019 run flagged 2,177 cells in 334 stocks (median 5 cells per flagged stock, at most 30; 1,484 put cells, 693 call cells; 2,173 sell). Of those 334 stocks, 72 are admitted in 2018 and 25 in 2019.
- About 3,500 flagged contract rows per session in the development folds (2,181,721 rows over five 182-day validation periods, classifier document section 2).
- The classifier's 9 features hold no stock identity and no volatility level other than the distance $z$ (measured in the stock's own at-the-money implied scale $\kappa^{\text{iv}}$). Its probabilities are therefore close to one pooled distribution of the standardized move, conditioned on days to expiry, tenor, momentum and dividends. In the late-2018 fold the in-the-money rate was 7.9% against 3.6% in training (classifier document section 8): it does not see a regime change coming.

## Notation

Symbols of `mio-inputs` keep their meaning: stock $n$, session $d$, contract $k$ with strike $s_k$, expiry date $\tau$, days to expiry $t_{\tau,d}$, bucket $g$, scored year $u$, flagged cells $\mathcal A_u$, stock price $S_{n,d}$, expiry price $p_{n\tau}$, distance $z_{k,d}$, scale $\kappa^{\text{iv}}_{n\tau,d}$, probability $\text{prob}^{u}_{k,d}$, payoff $\text{pay}_k$. New here, as upright words so no letter gets a second meaning:

- $\text{curve}_{n\tau,d}(s)$: the chance, seen from session $d$, that $p_{n\tau}\le s$ (the marginal distribution of the expiry price).
- $\text{ret}_{n,d}:=\ln(S_{n,d}/S_{n,d^-})$: the stock's log return over one session ($d^-$ is its previous session).
- $\text{fac}_{q,d}$, $\text{load}_{n,q}$, $\text{own}_{n,d}$: the return of common factor $q$ on session $d$, stock $n$'s sensitivity to it, and what is left: $\text{ret}_{n,d}=\sum_q \text{load}_{n,q}\,\text{fac}_{q,d}+\text{own}_{n,d}$.
- $\omega\in\Omega$: one scenario and the set of scenarios (no relation to the archived chain's symbols).
- $\text{cum}_{n\tau}(\omega)$: the stock's simulated total log return from $d$ to $\tau$ in scenario $\omega$. $\text{unif}_{n\tau}(\omega)\in(0,1)$: its rank among the scenarios, divided by their number. $\tilde p_{n\tau}(\omega)$: the simulated expiry price.

## 1. What the copula is defined over

**Observation.**

| Choice | Payoff correctness | Dimension | Estimable on 3-6 years | Walk-forward |
|---|---|---|---|---|
| Stock expiry prices (per stock, per expiry date) | Exact: all contracts on one stock and expiry read one price, so strikes are ordered, a put and a call cannot both pay, and depth in the money is carried | 614 stocks; about 2 to 8 expiries each inside 8-60 days | Yes: every session's return of every admitted stock is an observation, flagged or not | Clean: returns before year $u$; the coordinate (a stock) means the same thing every year |
| Cell outcomes (the bet of a cell and expiry) | Approximate: a cell averages strikes and entry days; a position is not a cell | Up to 29,472; about 2,000 flagged, a different set each year | Poor: an outcome is zero most of the time with a rare loss; 48% of flagged sell cells never had a losing expiry, so their own history holds no tail and no joint tail | Awkward: the cell set of year $u$ did not exist as such before |
| Contract in-the-money indicators | Wrong without more: an indicator does not say how far in the money | About 3,500 per session | Poor: rare binary events carry little dependence information | Clean but uninformative |

Established: for discrete outcomes the copula is not unique and rank-based dependence measures depend on the margins (Genest and Nešlehová 2007, ASTIN Bulletin 37(2):475-515; abstract and non-uniqueness confirmed). Cell outcomes and indicators are discrete or have a large atom at zero. My inference: a threshold model for the indicators of one stock and expiry needs one latent variable with thresholds ordered by strike, and that variable is a monotone transform of the expiry price. Done properly, the contract-level model is the stock-level model with the depth thrown away.

**Proposed response.** Coordinates are (stock, expiry date). Cells and flags decide only which contracts are offered; they do not enter the dependence model.

## 2. How the classifier's probabilities enter

**Observation.** For an out-of-the-money put, in the money means $p_{n\tau}<s_k$; for a call, $p_{n\tau}>s_k$. So on the ladder of one stock and expiry at session $d$:

```math
\text{curve}_{n\tau,d}(s_k)=\text{prob}^{u}_{k,d}\ \ (\text{put}),\qquad
\text{curve}_{n\tau,d}(s_k)=1-\text{prob}^{u}_{k,d}\ \ (\text{call}).
```

Puts give the curve below the stock price and calls above it, out to distance 3 on each side. `mio-inputs` defines $\text{prob}^{u}_{k,d}$ for every complete row of year $u$, not only flagged ones; the classifier was chosen and checked on flagged cells only, so its use on the rest of the ladder is an extension that needs its own check (section 5, V1).

| Route | What it does | What is lost |
|---|---|---|
| (a) Marginal constraint (recommended) | Build $\text{curve}_{n\tau,d}$ through the ladder points; simulate ranks; price $=\text{curve}^{-1}(\text{rank})$ | Nothing by construction: the share of scenarios in which contract $k$ is in the money equals $\text{prob}^{u}_{k,d}$. Needs three stated rules (below) |
| (b) Latent threshold for binary outcomes (Gaussian or t factor, as in credit portfolios) | Contract $k$ pays when a latent variable crosses a threshold set by its probability | Depth: a separate "loss given in the money" model is needed, and if it does not move with the common factor it understates crashes, when options finish deeper. Dependence estimated from rare binaries is weak, and the latent copula family then drives the tail: Frey, McNeil and Nyfeler (2001, Risk 14(10):111-114) show latent-variable default models are badly specified by correlations alone and carry considerable model risk (abstract confirmed; the t-against-Gaussian numbers of Frey and McNeil 2003, Journal of Risk, were not readable here and are not quoted) |
| (c) Probabilities for expected value only; scenarios from history as they are | Two unrelated models | Coherence: a contract can have a 5% classifier probability and never pay in any scenario. A sizing step reads that as free premium; the retired chain recorded the same failure for a short option beyond the furthest sampled price (ADR-0327 addendum, cited in the 2026-11-29 objective note) |

Reweighting historical scenarios until they match the probabilities (entropy pooling; Meucci 2008, Risk 21(10), arXiv 1012.2848 confirmed) is a fourth route. My inference: with several constraints per stock and expiry and far more constraints than independent historical windows, the weights collapse onto a few scenarios; not proposed.

**Proposed response: route (a), with three rules stated in advance.**

1. *Order.* The classifier is not constrained to be monotone in the strike. Repair the ladder to a non-decreasing curve before use and report the size of the repair. Sorting a non-monotone estimate of a monotone curve cannot increase its error (Chernozhukov, Fernández-Val and Galichon 2010, Econometrica 78(3):1093-1125; abstract confirmed). `dskit/pipeline/libs/binary_coherence.py` already has the ladder relation (`Chain`) and a projection onto coherent probabilities; it is written for quoted intervals, so its fit to bare probabilities is to be checked before reuse.
2. *Between strikes.* Linear in $z$ between adjacent points (`GridCurve` in `predictive_cdf.py` is this object).
3. *Beyond the outermost point (depth).* The classifier gives the chance of passing distance 3 but not how far past. Default: the pooled empirical distribution of how far realized standardized moves went beyond that distance, by side and bucket $g$, from the training period of $u$, dead names kept (takeover jumps and bankruptcies are in it). A parametric tail (generalized Pareto; `SemiparametricGPDTailCDF` exists) is the challenger. This is a model of the tail, not a filled input, and it is the least supported part of the design.

A ladder with too few complete rows on a side gives no curve and the stock-expiry is not offered; nothing is filled. A parametric family fitted to the ladder points (for example a skewed t in $z$) is an alternative to rules 1 and 2; it smooths noise but its tail is then the family's assumption rather than data. Not preferred.

## 3. Dependence family

**Observation.** With 754 to about 1,510 sessions before year $u$, 614 stocks, ragged admission and two stress episodes before 2020:

| Family | Estimation cost | Tail behaviour | Failure modes here | What the literature shows |
|---|---|---|---|---|
| Historical days resampled in blocks, ranks only (empirical copula; filtered historical simulation) | None per pair; a resampling | Whatever happened: lower and upper tails may differ; sector moves kept | Cannot make a joint state not in the window; a 42-session horizon has about 18 non-overlapping windows in 3 years; needs every stock on every drawn day (fails on the ragged panel unless split into factors) | Barone-Adesi, Giannopoulos and Vosper (1999, J. Futures Markets 19(5):583-602): resampled standardized return vectors capture co-movement without a correlation matrix, with options fully revalued (confirmed). Pritsker (2001 Fed working paper; journal version not checked): plain historical simulation responds too slowly to changes in risk, and the filtered form still needs care with changing correlations and window length (working-paper abstract confirmed) |
| Factor copula, Gaussian or t (market plus sector or statistical factors) | Loadings: one regression per stock, on its own history. Degrees of freedom: a pair or composite likelihood | Gaussian: no limiting tail dependence. t: one shared shock thickens every tail, equally up and down | Symmetry; degrees of freedom rest on two episodes; static | Krupskii and Joe (2013, J. Multivariate Analysis 120:85-101): the number of dependence parameters grows in proportion to the number of variables rather than its square, with tail dependence and asymmetry available; fits return data well against truncated vines (confirmed). Opschoor, Lucas, Barra and van Dijk (2021, JBES 39(4):1066-1079): closed-form multi-factor copulas on 100 US stocks, 2001-2014; multi-factor beats one factor; grouping by industry beats size, value or momentum (confirmed) |
| Skewed t factor copula | Simulation-based estimation, no closed-form density | Lower tail stronger than upper | The asymmetry parameter would be fitted on two episodes; the largest published stock application is 100 names | Oh and Patton (2017, JBES 35(1):139-154): all S&P 100 constituents, daily; dependence is heterogeneous, has tail dependence, and is stronger in crashes than in booms (working-paper abstract confirmed) |
| Dense Student t with shrinkage (the retired chain's object) | Pair statistics plus an eigenvalue repair; measured 0.54 s at 1,328 coordinates on synthetic data | As t above | 188,191 stock pairs against at most 1,510 sessions: the matrix is mostly shrinkage; symmetric | Ledoit and Wolf (2004, J. Multivariate Analysis 88(2):365-411): a shrunk sample matrix is well conditioned and optimal among such combinations when variables and observations grow together (confirmed). Creal and Tsay (2015, J. Econometrics 189(2):335-345): on 200 series a grouped t copula beat seven alternatives (confirmed) |
| Vine copulas | One pair copula per edge, fitted in sequence; structure search | Pair-specific, asymmetric | 188,191 possible edges; needs complete rows; structure choice is noise at this length; hard to freeze per year; no ready Julia sampler for truncated vines (2026-11-28 note) | Brechmann, Czado and Aas (2012, Canadian J. Statistics 40(1):68-85): truncation and simplification make vines usable, shown on 19 variables (confirmed). Sparse selection in hundreds of dimensions exists (Nagler, Bumann and Czado, arXiv 1801.09739; not read) |
| Regime mixture (calm and crash copulas) | Latent-state likelihood | Crash state carries the joint tail | Two crash episodes cannot identify a crash state | Longin and Solnik (2001, J. Finance 56(2):649-676): correlation rises in bear markets, not bull markets; normality rejected for the lower tail only (confirmed). Ang and Chen (2002, J. Financial Economics 63(3):443-494): downside correlations with the market exceed the normal benchmark by 11.6% on average; upside ones do not (confirmed). Diks, Panchenko, Sokolinskiy and van Dijk (2014, J. Economic Dynamics and Control 48:79-94): adding a lower-tail component to a t copula mattered out of sample when variables fell together (confirmed) |

Two inferences of mine follow from the table.

- *Breadth and depth.* A copula produces ranks. In a crash scenario many stocks sit near their lowest ranks; the price each reaches is its own marginal's low quantile. In a broad sell-off such as late 2018 most stocks are at low ranks together, so an empirical template should reach near-full breadth, and windows touching February 2018 or late 2018 are a visible share of 2017-2019 (general market knowledge; not measured here). What 2017-2019 cannot supply is the depth of February to March 2020 measured in units of the implied scale quoted in mid-February. That sits in rule 3 of section 2 and in the classifier's regime blindness, not in the family choice.
- *Why not filter volatility out.* Filtered historical simulation divides each return by a volatility estimate and multiplies by today's. Here the marginal already carries today's scale. Filtering each stock separately would also remove the market-wide volatility burst that makes many stocks reach their tails together; ranks of unfiltered multi-session returns keep it. So: resample raw returns, use ranks only.

**Proposed response.** Take the dependence from resampled history, split by factors so the ragged panel is usable, and keep the built t copula as fallback and comparator.

- Factors: the equal-weighted mean return of the stocks admitted on the day, plus a small declared number of statistical factors from the same panel. Sector labels are not onboarded (none found in the child); adding them means a new point-in-time source through onboarding. Default: statistical factors only.
- Loadings: least squares per stock on its own admitted sessions before year $u$.
- Asymmetry and sector clustering come from the factor history itself; no parameter is fitted to them.

## 4. Overlapping horizons and weekly expiries

**Observation.** At one session the book holds positions entered on different days with expiries one week apart. Two constructions:

- *One path, many horizons.* Simulate one joint path of daily returns for all stocks out to the furthest expiry; every (stock, expiry) reads the total return up to its own date. Two expiries of one stock share the path up to the nearer one, so they are strongly but not perfectly linked, as in reality. Mapping each horizon's rank through its own marginal while taking the rank pattern from history is the reordering method used for weather ensembles across locations and lead times (the Schaake shuffle, Clark et al. 2004, J. Hydrometeorology 5(1):243-262; ensemble copula coupling, Schefzik, Thorarinsdottir and Gneiting 2013, Statistical Science 28(4):616-640; both confirmed at abstract level). It assumes the rank pattern is stable over time.
- *One horizon per coordinate.* A static copula over (stock, bucket $g$): 2,456 coordinates. Two expiries in one bucket share a draw (perfectly linked, which overstates risk slightly); buckets are linked only through the fitted matrix; there is no path.

**Proposed response: one path.** For scenario $\omega$ at session $d$, draw blocks of consecutive historical sessions (stationary bootstrap, Politis and Romano 1994, JASA; from memory) until the furthest horizon is covered, and set

```math
\text{cum}_{n\tau}(\omega)=\sum_{\text{sessions of the path up to }\tau}\Big(\sum_q \text{load}_{n,q}\,\text{fac}_{q,\cdot}+\text{own}_{n,\cdot}\Big),\qquad
\tilde p_{n\tau}(\omega)=\text{curve}_{n\tau,d}^{-1}\big(\text{unif}_{n\tau}(\omega)\big).
```

- The factor terms are read on the drawn sessions, which every scenario has. A stock's own term is read on the same sessions when the stock was admitted then; otherwise a block of its own admitted sessions is drawn for it. That keeps the common crash days for every stock and gives up only the residual link for stocks that did not exist on those days. This is my construction, not a published one; V2 and V4 test it.
- Serial dependence: inside a block, days keep their order, so volatility clustering and multi-week drifts survive up to the block length. Short blocks give more variety and understate multi-week tails; long blocks do the reverse with about 18 independent 42-session windows in three years. Default mean block 21 sessions, with 5, 10 and 42 reported as sensitivity. The choice cannot be tuned meaningfully inside 2017-2019.
- A history window enters year $u$ only if its last session is before year $u$ (A0003 label rule).
- Positions with fewer than 8 days to expiry have no classifier probability (owner question 4).
- Across solves: scenario sets are redrawn each week; realized results of overlapping cohorts are serially dependent, which matters for the tests of section 5, not for the draw.

## 5. Out-of-sample validation, 2020-2023

**Observation.** We have, for every expiry through 2023: the expiry price, the in-the-money labels, the per-expiry bets and weekly sums of the cell test. Marginals are fixed across candidates, so differences are dependence only. Path rules that bind: proper scores only and no evaluation subset chosen by outcomes (A0002), block-robust intervals (A0005), the five pre-declared regimes S0 to S4 (A0007).

**Proposed response.** Candidates: independence, Gaussian, Student t (existing package), the factor rank template. One cohort per weekly expiry at a fixed lead, about 208 cohorts.

| Check | What is compared | Tool |
|---|---|---|
| V1 Marginal | Size of the monotone repair; calibration of the curve off the flagged cells; for contracts that finished in the money, where the realized depth fell in the simulated depth distribution | `distribution_scores` (`PitCalibration`, `Crps`) exist |
| V2 Breadth | Share of scored stocks (and of contracts) finishing in the money on an expiry date against its simulated distribution: its position in that distribution, and a Brier score at declared share levels. Independence should fail this plainly | `BreadthScore` exists |
| V3 Reference-book loss | A book fixed in advance and blind to the model: every flagged sell contract at the bid with the cell test's own shares. Realized result at expiry against the scenario distribution: position (PIT), CRPS, CRPS weighted to the loss tail, Berkowitz test, counts of results beyond the simulated 5% and 1% levels | `Crps`, `ThresholdWeightedCrps`, `BerkowitzTest` exist |
| V4 Pair tails | Observed against simulated joint-low and joint-high shares, the two sides separately (a t copula predicts they are equal) | `exceedance_diagnostics`, `CoExceedanceReport` exist |
| V5 Crash windows | For cohorts entered before each pre-declared regime: was the realized loss inside the simulated range, and at what position. Report only; never a selection rule | Reads V3 output |
| V6 Whole-vector scores | Energy score and variogram score of the return vector per expiry date | Not in dskit (grep found neither) |

Established: the energy score generalizes the CRPS to vectors (Gneiting et al. 2008, TEST 17(2):211-235; confirmed) but is weak at detecting a wrong dependence structure, which motivated the variogram score (Scheuerer and Hamill 2015, Monthly Weather Review 143(4):1321-1334; confirmed; they advise reading several scores). Scores of a sum or a count are proper for that sum or count but do not identify the full joint law; that is acceptable because the sum is what a sizing step uses. Paired differences are tested on gapped blocks with the existing `QuarterAlignedBlocks` and `BlockedComparison`.

Power, stated before any outcome is read: about 10 results are expected beyond a 5% level and 2 beyond a 1% level in 208 cohorts, and the cohorts overlap. The data can reject independence and probably separate symmetric from asymmetric tails; they cannot rank close candidates. Four candidates on four years is also a small many-attempts family and should be reported as one.

## 6. The retired code and documents

| Item | Verdict | Note |
|---|---|---|
| `julia/DskitCopulas` (fit, score, sample; Student t, Gaussian, independence; ragged pairs; exceedance diagnostics) | Reuse unchanged | A coordinate is any string: (stock, bucket) instead of (stock, rank). Input PITs become $\text{curve}_{n\tau,a}(p_{n\tau})$ from origin $a$. Its sign estimator needs only the side of the median, which the ladder gives directly |
| Stage 11 payoff lines and "all contracts on one coordinate read one price" | Reuse unchanged | With expiry date $\tau$ in place of the rank |
| `dskit/pipeline/blocked_comparison.py`, `copula_diagnostics.py`, `distribution_scores.py` | Reuse unchanged | V2 to V5 |
| Child `index_options/joint_scenarios.py` (`JointScenarioGenerator`, `EmpiricalCopula`: block-resampled whole days, horizon sums, midranks) | Change | It is the core of the primary design, but it needs every stock on every drawn day, takes forecast grids as marginals, and is wired to the weekly Kelly sizer. The generic part (rank template, factor split) belongs in dskit |
| Stage 9 joint record | Change | Rows become (origin, stock, expiry date, PIT under the classifier curve), known at expiry. The date-bound reader rules (`ChainRecordFile`) carry over; the writer belongs to the retired chain |
| Stage 10 centring assumption | Change | "PITs centred on one half" now rests on the classifier's median; `PitCentringCheck` must be rerun on it |
| ADR-0332 procedure and its two configs (settings on 2019, one confirmation on 2020Q1-2021Q2) | Change | The machinery (`NominatingScreen`, `ConfirmationLadder`) is generic; the windows contradict the yearly walk-forward and need a new decision record |
| Stages 2 to 8 (network forecast, forecast CDF, raw PIT, counters, correction maps), the 32-stock roster, (stock, expiry rank) cells | Drop | Replaced by A0012 and A0013 |
| `MioChain` generated steps for those stages; ADR-0333 scenario programs as written | Drop for now | They assume the retired inputs; a formulation is not defined |
| `LatentCopula` in `children/crypto_trading/sizing.py` (one-factor Gaussian threshold model for binaries, correlation declared) | Do not reuse | It is route (b) of section 2 |

## Recommendation

**Primary: factor rank template with classifier marginals.** Sections 1, 2(a), 3 and 4 together. Per scored year $u$: loadings and the factor history are fixed from sessions before $u$; per solve session: curves from that day's probabilities, one resampled path, ranks, prices, payoffs.

- dskit (generic, needs a decision record before code): a marginal-from-threshold-probabilities curve (repair, interpolation, declared tail) assembled from `binary_coherence` and `predictive_cdf` parts; a rank-template generator (block resampling, factor split, ragged panel), graduating the child's `EmpiricalCopula`; energy and variogram scores if V6 is wanted.
- Child (thin): one JSON per year in which only dates change (as A0012 does); an adapter from rows $(k,d,\text{prob})$ to ladder points; the reference book of V3.
- Data: daily prices already held for the 614 stocks; no new source at the defaults.
- Compute (arithmetic, not measured): the return panel is under 10 MB; 10,000 scenarios for about 3,500 contracts is a 140 MB single-precision payoff matrix per solve; the validation is about 208 cohorts by four candidates. No timing is claimed until a pilot is timed.

**Fallback: the existing Student t / Gaussian copula on (stock, bucket) coordinates** with the same marginals. No new dependence code; measured 0.54 s to fit and 0.48 s per 2,048 draws at 1,328 coordinates on synthetic data, so 2,456 coordinates is well inside the machine. Use it if the template fails V2 or V4, or if no new dependence code is wanted. It runs as a comparator either way.

**Not recommended:** cell-level or indicator-level copulas, vines, a fitted skewed t or fitted regime mixture (two episodes cannot support their extra parameters), entropy reweighting.

## Open owner decisions

1. **Design.** (a) Primary as above, t copula as comparator [recommended]; (b) the existing t copula only; (c) build both and let V2 to V5 decide.
2. **Longer history for the common factors.** Only the factor paths need crash history; loadings can stay on each stock's own data. (a) 2017 on only, as the run's conditions state [default]; (b) onboard a longer daily market series (dated before every scored year, stock returns only, no options) so that 2008 and 2011 are in the template. This is outside the stated conditions and touches A0009's spirit, so it is yours to decide.
3. **Depth beyond what history holds.** (a) None: report whether each realized loss was inside the simulated range (V5) [default]; (b) add declared stress scenarios with a declared weight, for example every stock at a stated low quantile of its curve; (c) require a later formulation to cap depth (bought wings), which makes the tail rule matter less.
4. **Positions with fewer than 8 days to expiry** (no classifier probability). (a) Keep the last curve from 8 days out; (b) extend classifier scoring below 8 days (changes A0013); (c) a pooled empirical curve in $z$ for the last week.
5. **Refit of the dependence inside a scored year.** (a) Fixed for the year from data before it, like the cells and the classifier [default]; (b) extended every week to the latest session whose window has closed (still no look-ahead; the 2020 crash would enter the template from spring 2020).

## Sources

Project (read in the worktree at origin/main 07a45d71): `docs/explanations/mio-inputs.tex`, `option-miscalibration-test.tex`, `itm-classifier-training.tex`, `archive/mio-chain-20261130/mio-forecast-to-scenarios.tex` (stages 9 to 11), ADR-0331 with amendment 1 and ADR-0332 in `docs/architecture/decision-log.md`, `julia/DskitCopulas/README.md`, `dskit/pipeline/libs/copula.py`, `copula_selection.py`, `copula_diagnostics.py`, `blocked_comparison.py`, `distribution_scores.py`, `libs/binary_coherence.py`, `libs/predictive_cdf.py`, `children/index_options/index_options/joint_scenarios.py`, research notes of 2026-11-28 (joint dependence), 2026-11-29 (objective), 2026-12-02 (dead names and crash), 2026-12-05 (pooled cell test), `/mnt/d/survivorship-20261201/ml-plan-20261204/research/07-dependent-observations.md`. Small reads: `test-results-20261204/admission-years.csv`, `flagged-cells-admitted-2017-2019.csv`, `flagged-cells-admitted.csv` (counts only).

Literature, with what was checked on 2026-12-07 (abstract or record unless stated):

- Oh and Patton 2017, JBES 35(1):139-154, [doi 10.1080/07350015.2015.1062384](https://doi.org/10.1080/07350015.2015.1062384); [Fed working paper](https://www.federalreserve.gov/econres/feds/modelling-dependence-in-high-dimensions-with-factor-copulas.htm).
- Opschoor, Lucas, Barra and van Dijk 2021, JBES 39(4):1066-1079, [open copy](https://repub.eur.nl/pub/128232).
- Krupskii and Joe 2013, J. Multivariate Analysis 120:85-101, [record](https://econpapers.repec.org/RePEc:eee:jmvana:v:120:y:2013:i:c:p:85-101).
- Creal and Tsay 2015, J. Econometrics 189(2):335-345, [record](https://econpapers.repec.org/RePEc:eee:econom:v:189:y:2015:i:2:p:335-345).
- Ledoit and Wolf 2004, J. Multivariate Analysis 88(2):365-411, [record](https://econpapers.repec.org/RePEc:eee:jmvana:v:88:y:2004:i:2:p:365-411).
- Brechmann, Czado and Aas 2012, Canadian J. Statistics 40(1):68-85, [record](https://nr.no/publikasjon/912392/).
- Longin and Solnik 2001, J. Finance 56(2):649-676, [record](https://econpapers.repec.org/RePEc:bla:jfinan:v:56:y:2001:i:2:p:649-676).
- Ang and Chen 2002, J. Financial Economics 63(3):443-494, [record](https://ideas.repec.org/a/eee/jfinec/v63y2002i3p443-494.html).
- Diks, Panchenko, Sokolinskiy and van Dijk 2014, J. Economic Dynamics and Control 48:79-94, [record](https://econpapers.repec.org/RePEc:eee:dyncon:v:48:y:2014:i:c:p:79-94).
- Frey, McNeil and Nyfeler 2001, Risk 14(10):111-114, [record](https://www.risk.net/derivatives/credit-derivatives/2194246/copulas-and-credit-models); Frey and McNeil 2003, Journal of Risk, [author copy](https://www.wu.ac.at/fileadmin/wu/d/i/statmath/Publications/Publications_Frey/Journal_Papers/frey-mcneil-JoR.pdf) (outline only; body not readable here).
- Genest and Nešlehová 2007, ASTIN Bulletin 37(2):475-515, [record](https://www.cambridge.org/core/product/B1857CBA9F03491F6CD41B85A553E977).
- Barone-Adesi, Giannopoulos and Vosper 1999, J. Futures Markets 19(5):583-602, [record](https://econpapers.repec.org/RePEc:wly:jfutmk:v:19:y:1999:i:5:p:583-602); Pritsker 2001, [Fed working paper](https://www.federalreserve.gov/econres/feds/the-hidden-dangers-of-historical-simulation.htm).
- Clark, Gangopadhyay, Hay, Rajagopalan and Wilby 2004, J. Hydrometeorology 5(1):243-262, [record](https://pubs.usgs.gov/publication/70027101); Schefzik, Thorarinsdottir and Gneiting 2013, Statistical Science 28(4):616-640, [arXiv 1302.7149](https://arxiv.org/abs/1302.7149).
- Chernozhukov, Fernández-Val and Galichon 2010, Econometrica 78(3):1093-1125, [doi 10.3982/ECTA7880](https://doi.org/10.3982/ECTA7880).
- Gneiting, Stanberry, Grimit, Held and Johnson 2008, TEST 17(2):211-235, [doi 10.1007/s11749-008-0114-x](https://link.springer.com/doi/10.1007/s11749-008-0114-x); Scheuerer and Hamill 2015, Monthly Weather Review 143(4):1321-1334, [copy](https://repository.library.noaa.gov/view/noaa/22327).
- Meucci 2008, Risk 21(10), [arXiv 1012.2848](https://arxiv.org/abs/1012.2848).
- Not re-fetched, cited from memory or from earlier notes: Politis and Romano 1994 (JASA); Berkowitz 2001 (JBES); Demarta and McNeil 2005 (International Statistical Review 73(1):111-129; abstract confirmed, tail formula taken from ADR-0331); Nagler, Bumann and Czado (arXiv 1801.09739).

## Question

How should index_options build joint scenarios (the copula step) now that the procedure is the cell test (A0012) plus the in-the-money classifier (A0013), under the conditions of the run: 614 stocks, flagged cells that change each year, a Bernoulli probability per contract-day instead of a forecast CDF, yearly walk-forward on data from 2017, no imputed inputs, one desktop? Owner request of 2026-12-07. Research only: nothing was fitted, no bulk data read, nothing dated 2024 or later requested or read. No MIO is assumed (A0010 retired); nothing here defines an objective, a constraint or a decision variable.

Revised 2026-12-07 after an adversarial review (Claude Opus 5.5): recommendation order reversed, a measured figure corrected, scope cut, the conditions for section 2 made explicit.

## Finding

**TL;DR.**

- **Define the copula over stocks, not cells or contracts.** One simulated expiry price per (stock, expiry date); every contract on it reads that price through its own strike. This keeps payoffs consistent (depth in the money, puts against calls, strike order). The dimension is the stocks with flagged cells in year $u$ (334 for 2020), at most 614.
- **The classifier's probabilities can serve as the marginal, under conditions not yet checked.** Across one stock-expiry ladder they are, if valid, points on the distribution of the expiry price. That needs calibration off the flagged cells, a monotone ladder, put/call agreement at the money and a stated rule beyond distance 3 (section 2). None of these was checked when the classifier was chosen.
- **The copula sets breadth; the marginal sets depth.** Beyond distance 3 the classifier says nothing. That gap, not the copula family, is the largest risk for a short-wing book.
- **First: the existing Student t / Gaussian package** (`julia/DskitCopulas`, built and reviewed), unchanged, on (stock, days-to-expiry bucket) coordinates, with independence as the control. Its fit is pairwise over overlapping origins, so the ragged panel needs no new code.
- **Challenger only on failure:** a factor rank template from block-resampled history (one path for all expiries, asymmetric tails). It is my own construction, unpublished, and needs new dskit code; build it only if the t copula fails the breadth (V2) or pair-tail (V4) check.
- **Limit that no design removes:** the 2020 training period holds two stress episodes (February 2018, late 2018). 2020-2023 can reject independence; it cannot rank close candidates.

## Conditions that shaped the answer (measured, small reads only)

- 343 of the 614 tested stocks carry an admission year after 2017 (`admission-years.csv` joined to `stocks-tested-admitted.csv`: 103 in 2018, 75 in 2019, 64 in 2020, 66 in 2021, 35 in 2022); the other 271 have no admission row. Reproduced.
- The pooled 2017-2019 run flagged 2,177 cells in 334 stocks (median 5 per stock, at most 30; 1,484 put, 693 call; 2,173 sell, 4 buy). Of the 334 stocks, 237 have no admission row, 72 are admitted in 2018 and 25 in 2019. Reproduced. So for the 2020 book, under the strictest reading of admission, every stock has at least 2019 and 309 of 334 have 2018-2019.
- 45% of the 2,173 flagged sell cells of that run never had a losing expiry in 2017-2019 (recomputed from `bets-admitted.parquet`, expiries to 2019-12-31; the 48% quoted elsewhere is the 2017-2022 run's 1,959 sell flags, also reproduced).
- About 3,500 flagged contract rows per session in the development folds (2,181,721 rows over five 182-day validation periods, classifier document section 2; arithmetic).
- The classifier's rows are out-of-the-money contracts with $0<|z|<3$ and 8 to 60 days (dataset `itm-v20261205b`, column statistics of $z$ read from file metadata only). Its 9 features hold no stock identity and no volatility level other than $z$; no monotone constraint is set (`choice-final.json`). In the late-2018 fold the in-the-money rate was 7.9% against 3.6% in training (classifier document section 8).

## Notation

Symbols of `mio-inputs` and of the cell-test document keep their meaning: stock $n$, session $d$, contract $k$ with strike $s_k$, expiry date $\tau$, days to expiry $t_{\tau,d}$, bucket $g$, scored year $u$, flagged cells $\mathcal A_u$, rows $\mathcal S_u$, stock price $S_{n,d}$, expiry price $p_{n\tau}$, distance $z_{k,d}$, scale $\kappa^{\text{iv}}_{n\tau,d}$, probability $\text{prob}^{u}_{k,d}$, payoff $\text{pay}_k$. New here, as upright words:

- $\text{curve}_{n\tau,d}(s)$: the chance, seen from session $d$, that $p_{n\tau}\le s$.
- $\text{ret}_{n,d}:=\ln(S_{n,d}/S_{n,d^-})$: one-session log return ($d^-$ the previous session).
- $\omega$: one scenario ($\Omega$ of the archived chain is not reused). $\text{unif}_{n\tau}(\omega)\in(0,1)$: the copula draw for (stock, expiry). $\tilde p_{n\tau}(\omega)$: the simulated expiry price.

## 1. What the copula is defined over

**Observation.**

| Choice | Payoff correctness | Dimension | Estimable on 3-6 years |
|---|---|---|---|
| Stock expiry prices | Consistent: all contracts on one stock and expiry read one price | Stocks with flagged cells (334 in 2020) | Yes: every session's return of every stock is an observation, flagged or not |
| Cell outcomes | Approximate: a cell averages strikes and entry days | About 2,000 flagged, a different set each year | Poor: 45% of flagged sell cells never lost in 2017-2019, so their history holds no tail |
| Contract in-the-money indicators | Incomplete: no depth in the money | About 3,500 per session | Poor: rare binaries carry little dependence information |

Established: for discrete outcomes the copula is not unique and rank-based dependence measures depend on the margins (Genest and Nešlehová 2007). Inference: a threshold model for the indicators of one stock and expiry needs one latent variable with thresholds ordered by strike, a monotone transform of the expiry price; the contract-level model is the stock-level model without depth.

**Proposed response.** Coordinates are stocks (with expiry date or bucket, section 4). Cells decide only which contracts are offered.

## 2. How the classifier's probabilities enter

**Observation.** For an out-of-the-money put, in the money means $p_{n\tau}<s_k$; for a call, $p_{n\tau}>s_k$. If the probabilities are valid, on the ladder of one stock and expiry at session $d$:

```math
\text{curve}_{n\tau,d}(s_k)=\text{prob}^{u}_{k,d}\ \ (\text{put}),\qquad
\text{curve}_{n\tau,d}(s_k)=1-\text{prob}^{u}_{k,d}\ \ (\text{call}).
```

On one ladder every feature but $z$ and the option type is shared, so the curve is the classifier's response in $z$. That is a distribution only if these hold, none of which the classifier's selection checked (it was chosen and judged on flagged rows only, pooled over stocks):

1. *Calibration off the flagged cells.* The curve uses every ladder row of $\mathcal S_u$, flagged or not. The fit used all complete rows, but calibration was reported only on flagged rows. `mio-inputs` also lists $\text{prob}^{u}_{k,d}$ as readable only for contracts in flagged cells; reading the rest of the ladder widens that (owner question 3).
2. *Per-stock meaning.* With no stock identity, the curve is the pooled law of the standardized move given the 9 features, not a stock-specific one. Its calibration per stock is unchecked.
3. *Monotonicity and agreement at the money.* No monotone constraint is set, and puts and calls are separate branches: the put curve just below $z=0$ and the call curve just above must meet.
4. *Coverage.* Rows exist only for $0<|z|<3$ and 8 to 60 days, at listed strikes.

| Route | What it does | What is lost |
|---|---|---|
| (a) Marginal constraint (proposed) | Curve through the repaired ladder points; draw ranks; price $=\text{curve}^{-1}(\text{rank})$ | Nothing at the ladder points after the repair (the scenarios reproduce the repaired probabilities) |
| (b) Latent threshold for binaries (credit-portfolio style) | Contract pays when a latent variable crosses its threshold | Depth needs a separate model; the latent family then drives the tail (Frey, McNeil and Nyfeler 2001: such models are badly specified by correlations alone and carry considerable model risk) |
| (c) Probabilities for expected value only, scenarios from history | Two unrelated models | Coherence: a contract can carry a 5% probability and never pay in any scenario |

Entropy pooling (Meucci 2008) is a fourth route; inference: with many constraints per stock-expiry and few independent windows, weights collapse onto few scenarios. Not proposed.

**Proposed response: route (a), with three rules stated in advance.**

1. *Order.* Repair the ladder to a non-decreasing curve and report the repair. Sorting a non-monotone estimate of a monotone curve does not increase its error (Chernozhukov, Fernández-Val and Galichon 2010). `binary_coherence.Chain` holds the ladder relation, but the module projects quoted mids through a QP; whether it fits bare probabilities is unchecked, and plain sorting needs no new code.
2. *Between strikes.* Linear in $z$ (`GridCurve` in `predictive_cdf.py`).
3. *Beyond the outermost point.* Rule 2 holds only between two ladder points. Past the outermost point on a side (at distance 3 at most, nearer when fewer strikes are listed) the default is the pooled empirical distribution of how far realized standardized moves went beyond that distance, by side and bucket, from the training period of $u$, dead names kept. `SemiparametricGPDTailCDF` is the challenger. A tail model, not a filled input, and the least supported part of the design.

A ladder with too few complete rows on a side gives no curve and the stock-expiry is not offered; nothing is filled.

## 3. Dependence family

**Observation.** 754 to about 1,510 sessions before year $u$; two stress episodes before 2020.

| Family | Cost | Tails | Failure modes here | Literature (established) |
|---|---|---|---|---|
| Block-resampled historical days, ranks only | None per pair | As history: asymmetric | No joint state outside the window; about 18 non-overlapping 42-session windows in 3 years; the child's `EmpiricalCopula` needs every stock on every drawn day | Barone-Adesi, Giannopoulos and Vosper (1999): resampled return vectors capture co-movement without a correlation matrix. Pritsker (2001 working paper): historical simulation reacts slowly to changing risk |
| Factor copula, Gaussian or t | Loadings per stock; degrees of freedom by likelihood | t: one shared shock, symmetric | Symmetry; degrees of freedom rest on two episodes | Krupskii and Joe (2013): O(d) parameters, good fit to returns against truncated vines. Opschoor, Lucas, Barra and van Dijk (2021): 100 US stocks 2001-2014; multi-factor beats one factor; industry grouping beats size, value, momentum |
| Skewed t factor copula | Simulation-based estimation | Lower tail stronger | Asymmetry fitted on two episodes | Oh and Patton (2017): S&P 100 daily; tail dependence, stronger in crashes than booms |
| Dense Student t with shrinkage (`DskitCopulas`) | Pair statistics plus eigenvalue repair; 0.54 s fit at 1,328 coordinates, synthetic (2026-11-28 note) | Symmetric | Most of the matrix is shrinkage at this length | Ledoit and Wolf (2004): shrunk matrix well conditioned. Creal and Tsay (2015): on 200 series (CDS and equities of 100 firms) a grouped t copula was preferred over seven alternatives |
| Vines | One pair copula per edge; structure search | Pair-specific | Structure is noise at this length; needs complete rows | Brechmann, Czado and Aas (2012): truncation makes vines usable, 19 variables |
| Regime mixture | Latent-state likelihood | Crash state | Two episodes cannot identify a crash state | Longin and Solnik (2001); Ang and Chen (2002): downside correlation exceeds the normal benchmark (11.6%); Diks et al. (2014): a lower-tail component mattered out of sample |

Inference (mine): in a broad sell-off most stocks sit at low ranks together under any family with a common shock; how far each falls is its marginal's tail. What 2017-2019 cannot supply is the depth of February-March 2020 in units of mid-February implied scale; that sits in rule 3 of section 2, not in the family choice.

**Proposed response.** The t copula (with Gaussian and independence as controls) from the existing package; the rank template only as a challenger if V2 or V4 fails.

## 4. Coordinates over horizons

**Observation.** At one session the book holds expiries a week apart.

- *One horizon per coordinate* (the first design). A static copula over (stock, bucket $g$): at most 334 × 4 coordinates in 2020. Two expiries in one bucket share a draw (perfectly linked, slightly overstating risk); buckets are linked only through the matrix; no path.
- *One path, many horizons* (the challenger). One joint path of daily returns out to the furthest expiry; each (stock, expiry) reads the total return to its date, ranked and mapped through its own curve. Reordering ranks taken from history is the Schaake shuffle / ensemble copula coupling of weather forecasting (Clark et al. 2004; Schefzik, Thorarinsdottir and Gneiting 2013), which assumes a stable rank pattern. Splitting returns into common factors plus own residuals so that stocks missing on a drawn day keep the common moves is my construction, not a published one.

**Fit input for the first design (inference).** The package fits from PITs per origin and coordinate. Classifier PITs on the training period of $u$ would be in-sample, since $\text{clf}_u$ is fitted on those rows. Use instead each stock's own rank of its realized bucket-horizon return among its sessions before $u$. The ranks are uniform by construction, the sign estimator needs only the side of the median, and pairs with short overlap fall to the package's zero prior. Prospective scoring in year $u$ uses classifier PITs, which are issued out of sample there.

Two rules either way: a history window enters year $u$ only if its last session is before year $u$ (A0003); positions under 8 days have no probability (A0013 is not changed here).

## 5. Out-of-sample validation, 2020-2023

**Observation.** For every expiry through 2023 we have the expiry price, the in-the-money labels and the cell test's bets. Marginals are fixed across candidates, so differences are dependence only. Binding rows: proper scores only and no subset chosen by outcomes (A0002), block-robust intervals (A0005), the five regimes S0 to S4 reported (A0007).

**Proposed response.** Candidates: independence, Gaussian, Student t. One cohort per weekly expiry at a fixed lead, about 208 cohorts. The lead is not chosen yet; it is declared in the run's configuration before any outcome is read (proposed: the first session with 22 to 35 days left; an owner decision). All tools exist.

| Check | What is compared | Tool |
|---|---|---|
| V1 Marginal | Repair size; calibration of the curve off the flagged cells and per stock group; where realized depth fell when in the money | `PitCalibration`, `Crps` |
| V2 Breadth | Share of stocks below a declared curve level on an expiry date against its simulated distribution; independence should fail plainly | `BreadthScore` (scores PIT shares at a level) |
| V3 Reference loss | A fixed evaluation sum, chosen before outcomes and blind to the model (every flagged sell contract, one unit each, at the bid): realized against simulated, by PIT, CRPS, tail-weighted CRPS, Berkowitz test, exceedance counts. An evaluation device, not a position rule | `Crps`, `ThresholdWeightedCrps`, `BerkowitzTest` |
| V4 Pair tails | Observed against simulated joint-low and joint-high shares, separately (the t copula predicts they are equal) | `exceedance_diagnostics`, `CoExceedanceReport` |
| V5 Crash windows | Realized V3 position for cohorts entered before each regime; report only | V3 output |

Paired differences use `QuarterAlignedBlocks` and `BlockedComparison`. Power, stated before outcomes: about 10 results beyond a 5% level and 2 beyond 1% in 208 cohorts (arithmetic: 208 x 0.05 and 208 x 0.01). The cohorts overlap, so the number of independent results is smaller. The data can reject independence and probably detect a lower tail heavier than the upper (V4); they cannot rank close candidates. Scores of a sum are proper for the sum but do not identify the joint law; whole-vector scores (energy, variogram; Gneiting et al. 2008, Scheuerer and Hamill 2015) are not in dskit and are not proposed.

## 6. The retired code and documents

| Item | Verdict | Note |
|---|---|---|
| `julia/DskitCopulas` (Student t, Gaussian, independence; pairwise overlap; exceedance diagnostics) | Reuse unchanged | Coordinates are strings: (stock, bucket). Fit input as in section 4 |
| `blocked_comparison.py`, `copula_diagnostics.py`, `distribution_scores.py` | Reuse unchanged | V1 to V5 |
| Stage 11 payoff rule "all contracts on one coordinate read one price" | Reuse | Expiry date in place of the rank |
| `PitCentringCheck` | Rerun | Centring now rests on the classifier's median |
| Child `joint_scenarios.py` (`EmpiricalCopula`) | Only if the challenger is built | Dense panel, forecast-grid marginals, wired to the retired Kelly sizer |
| ADR-0332 configs, Stages 2 to 10, `MioChain` steps, ADR-0333 programs | Not used | Retired inputs or windows; no formulation is defined |
| `LatentCopula` (crypto child) | Do not reuse | Route (b) |

## Recommendation

**First: classifier marginals + the existing t copula on (stock, bucket).** Sections 1, 2(a), 3 and 4 (first design). Per scored year $u$: the copula is fitted from return ranks before $u$; per session, curves from that day's probabilities, draws, prices, payoffs.

- No new dependence code. New code is limited to a child adapter from rows $(k,d,\text{prob})$ to repaired ladder curves, built from existing `GridCurve` and a sort, and the V3 sum. One JSON per year in which only dates change (as A0012 does). Whether the curve adapter is child-only or graduates to dskit is a sweep-then-decide question before code.
- Data: daily prices already held; no new source.
- Compute (arithmetic, not measured): 10,000 scenarios × 3,500 contracts is a 140 MB single-precision payoff matrix per solve; no timing is claimed until a pilot is timed.
- Gate before any copula work: V1 on 2017-2019 folds (calibration off the flagged cells, repair size, put/call agreement). If it fails, the marginal, not the copula, is the work.

**Challenger, only if the t copula fails V2 or V4:** the factor rank template (section 4), which needs a decision record and new dskit code.

**Not recommended:** cell- or indicator-level copulas, vines, fitted skewed t or regime mixtures, entropy reweighting, whole-vector scores.

## Open owner decisions

1. **Order.** (a) t copula first, template only on failure [recommended]; (b) the template first (the earlier version of this note).
2. **Pre-admission price history as dependence input.** A0009 and the cell test bar sessions before admission from entry and testing. Returns dated before year $u$ of a stock in the year-$u$ book carry no look-ahead, but their selection may bias them. (a) Admitted sessions only [default]; (b) all pre-$u$ sessions.
3. **Reading $\text{prob}^{u}_{k,d}$ on unflagged ladder rows,** beyond what `mio-inputs` lists. (a) Yes, after V1 passes [needed for route (a)]; (b) no, which leaves flagged points only and too few for a curve.
4. Deferred, not proposed now; ask if wanted: a longer market history (touches A0009), declared stress scenarios, scoring below 8 days (would change A0013), refitting inside a scored year, sector labels.

## Sources

Project (worktree at 07a45d71): `docs/explanations/mio-inputs.tex`, `option-miscalibration-test.tex`, `itm-classifier-training.tex`, archived `mio-forecast-to-scenarios.tex`, ADR-0331 and ADR-0332, `julia/DskitCopulas/README.md`, `dskit/pipeline/copula_diagnostics.py`, `blocked_comparison.py`, `distribution_scores.py`, `libs/binary_coherence.py`, `libs/predictive_cdf.py`, `index_options/joint_scenarios.py`, `configs/decisions/itm-w2020/choice-final.json`, research notes of 2026-11-28 and 2026-12-05. Small reads in `/mnt/d/survivorship-20261201/test-results-20261204/`: `admission-years.csv`, `stocks-tested-admitted.csv`, `flagged-cells-admitted-2017-2019.csv`, `flagged-cells-admitted.csv`, `bets-admitted.parquet` (four columns; maximum expiry 2023-12-29 checked from metadata first); file metadata of `ml-plan-20261204/dataset/itm-v20261205b/data`.

Literature, checked on 2026-12-07 against publisher or repository records (abstract level unless stated):

- Oh and Patton 2017, JBES 35(1):139-154, [doi 10.1080/07350015.2015.1062384](https://doi.org/10.1080/07350015.2015.1062384); [Fed working paper](https://www.federalreserve.gov/econres/feds/modelling-dependence-in-high-dimensions-with-factor-copulas.htm).
- Opschoor, Lucas, Barra and van Dijk 2021, JBES 39(4):1066-1079 (online 2020), [open copy](https://repub.eur.nl/pub/128232).
- Krupskii and Joe 2013, J. Multivariate Analysis 120:85-101, [record](https://econpapers.repec.org/RePEc:eee:jmvana:v:120:y:2013:i:c:p:85-101).
- Creal and Tsay 2015, J. Econometrics 189(2):335-345, [record](https://econpapers.repec.org/RePEc:eee:econom:v:189:y:2015:i:2:p:335-345).
- Ledoit and Wolf 2004, J. Multivariate Analysis 88(2):365-411, [record](https://econpapers.repec.org/RePEc:eee:jmvana:v:88:y:2004:i:2:p:365-411).
- Brechmann, Czado and Aas 2012, Canadian J. Statistics 40(1):68-85, [record](https://nr.no/publikasjon/912392/).
- Longin and Solnik 2001, J. Finance 56(2):649-676, [record](https://econpapers.repec.org/RePEc:bla:jfinan:v:56:y:2001:i:2:p:649-676).
- Ang and Chen 2002, J. Financial Economics 63(3):443-494, [record](https://ideas.repec.org/a/eee/jfinec/v63y2002i3p443-494.html); 11.6% from the abstract as quoted in secondary listings.
- Diks, Panchenko, Sokolinskiy and van Dijk 2014, J. Economic Dynamics and Control 48:79-94, [record](https://econpapers.repec.org/RePEc:eee:dyncon:v:48:y:2014:i:c:p:79-94).
- Frey, McNeil and Nyfeler 2001, Risk 14(10):111-114, [record](https://www.risk.net/derivatives/credit-derivatives/2194246/copulas-and-credit-models) (summary only).
- Genest and Nešlehová 2007, ASTIN Bulletin 37(2):475-515, [record](https://www.cambridge.org/core/product/B1857CBA9F03491F6CD41B85A553E977).
- Barone-Adesi, Giannopoulos and Vosper 1999, J. Futures Markets 19(5):583-602, [record](https://econpapers.repec.org/RePEc:wly:jfutmk:v:19:y:1999:i:5:p:583-602); Pritsker 2001, [Fed working paper](https://www.federalreserve.gov/econres/feds/the-hidden-dangers-of-historical-simulation.htm).
- Clark et al. 2004, J. Hydrometeorology 5(1):243-262, [record](https://pubs.usgs.gov/publication/70027101); Schefzik, Thorarinsdottir and Gneiting 2013, Statistical Science 28(4):616-640, [arXiv 1302.7149](https://arxiv.org/abs/1302.7149).
- Chernozhukov, Fernández-Val and Galichon 2010, Econometrica 78(3):1093-1125, [doi 10.3982/ECTA7880](https://doi.org/10.3982/ECTA7880).
- Gneiting et al. 2008, TEST 17(2):211-235, [doi](https://link.springer.com/doi/10.1007/s11749-008-0114-x); Scheuerer and Hamill 2015, Monthly Weather Review 143(4):1321-1334, [copy](https://repository.library.noaa.gov/view/noaa/22327).
- Meucci 2008, Risk 21(10), [arXiv 1012.2848](https://arxiv.org/abs/1012.2848).
- Not re-fetched in this review: Berkowitz 2001 (JBES), Politis and Romano 1994 (JASA; no longer relied on).

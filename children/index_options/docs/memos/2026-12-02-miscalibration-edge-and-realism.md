# DSKit memo: miscalibration, measured edge and trading realism

## TL;DR

DSKit's current direction is to find option prices that leave a positive average payoff after trading frictions; improving a forecasting model is one possible tool. The strongest recorded finding is selling mostly far-out-of-the-money options and holding them to expiry, with confirmation-period edges of roughly **0.07%–0.24% of the stock price per option** across several cohorts after bid/ask spreads. This comes with severe crash and takeover exposure: the COVID window erased **58.6% of gains earned outside it** in one diagnostic, while the new dividend and account machinery has not yet been integrated into a complete real-data strategy evaluation.

## Scope and evidence contract

**Prepared for Russell, 2 December 2026.** This memo summarizes existing evidence at repository commit `057c2543068cd9a481b9ee95b094248be98800ec`. It does not report a new fit, backtest, data pull or test-suite run. Historical findings, calculations from saved results, and synthetic accounting examples are identified separately.

The five reviewed wraps are `3d19d84a` (volatility zoo), `a425a879` (Julia optimization chain), `fe030b93` (options-edge implementation), `aaed1f21` (performance work), and `715db7ab` (mispricing studies and owner direction), plus the latest handoff `057c2543`. These span 30 November–2 December. The owner now directs the project toward finding, confirming and sizing option mispricing; the previous fixed recipe and MIO test plan are retired. [Current Path][path] · [Latest handoff][handoff]

The option studies use **2017–2023** data. The stock/strike screening study, called T6, discovers candidates in **2017–2020** and confirms them in **2021–2023**. Its primary analysis excludes positions whose lives overlap **15 February–30 June 2020**, by preregistered owner instruction; full-history results are reported alongside it. The **2024–2025 holdout remains sealed**, and 2026 is permanently excluded from empirical analysis. Synthetic test dates are unrelated to that seal. [Preregistration][prereg]

## 1. What changed in the meaning of edge

### Forecast accuracy is different from money left after costs

The 33-cell walk-forward forecasting zoo produced a best listed-strike Brier improvement of about **0.56%** over the centre-neutral market distribution. No cell passed the eligibility gate: the best result passed only **2 of 4 years and 1 of 5 regimes**, against requirements of at least 3 of 4 and 3 of 5. Tuning was not run. [Zoo findings][zoo] · [Wrap][mispricing-wrap]

A Brier score measures squared probability errors. For event outcome $y_i$ equal to 1 if the event occurred and 0 otherwise, forecast probability $p_i$, and $N$ scored events, its simple equal-weight form and relative improvement are:

```math
B=\frac{1}{N}\sum_{i=1}^{N}(p_i-y_i)^2,
\qquad
\text{gain}=100\left(1-\frac{B_{\mathrm{model}}}{B_{\mathrm{market}}}\right).
```

The evaluator aggregates its listed-strike scores with its own weighting; the formula explains the score, not a replacement evaluator. A **0.56% score gain means a score ratio of 0.9944**, not a 0.56% trading return. The model gained **4.82% on rising outcomes** and lost **4.60% on falling outcomes** across **187,805 evaluated rows**. A separate direction-free, folded-score diagnostic was **−0.15%** on the research proxy score. That proxy is not the primary listed-strike metric. [Zoo findings][zoo]

**Plain English:** the model's apparent advantage largely came from leaning toward rising stocks. It did not establish a reliable advantage in predicting how much stocks would move.

### Miscalibration asks whether priced probabilities match outcomes

Let $F_i^Q(z)$ be the option-price-implied probability of a standardized outcome at or below $z$, and $Y_i$ the realized standardized return. The calibration audit reports:

```math
\Delta(z)=100\left[\frac{1}{N}\sum_i\mathbf{1}(Y_i\le z)
-\frac{1}{N}\sum_i F_i^Q(z)\right]
\quad\text{percentage points}.
```

Across **327,488 market-eligible rows**, the reported gap at $z=0$ was **−5.80 percentage points**; at $z=-1.5$ it was **−1.70 points**. Negative means fewer outcomes finished below that threshold than prices implied. The directional pattern reversed in 2018 and 2022. [Calibration audit][calibration]

**Plain English:** compare the odds embedded in prices with how often the event actually happened. A mismatch is a research lead. Option prices also compensate sellers for bearing risk, so a probability gap alone does not prove a pricing mistake or a safe profit.

### The cash calculation is the economic test

For one option quoted per share, let $b$ be its entry bid, $a$ its ask, $S_0$ the entry stock price, $S_T$ the expiry stock price, $K$ the strike, $r$ the annual financing rate, and $\tau$ calendar days to expiry divided by 365. Expiry payoff $H$ is $\max(K-S_T,0)$ for a put and $\max(S_T-K,0)$ for a call. The saved study calculates:

```math
e_{\mathrm{sell}}=100\frac{b e^{r\tau}-H(S_T)}{S_0},
\qquad
e_{\mathrm{buy}}=100\frac{H(S_T)-a e^{r\tau}}{S_0}.
```

Units are **percent of entry stock price**, per option share. The study averages contracts within its date/expiry/strike bins before later summaries. It uses approximate annual 3-month Treasury rates, including **0.05% for 2021** and **5.07% for 2023**. [Calculation code][cost-code] · [Preregistration][prereg]

Here, **“after costs” means after crossing quoted bid/ask spreads and the specified rate adjustment**. It does not establish realized fills, capacity, commissions, broker margin, forced liquidation, or American assignment accounting.

A unit illustration using the measured **0.06833%** cohort mean: at an assumed $100 stock price and a 100-share contract multiplier, it corresponds to $100 × 100 × 0.0006833 = **$6.83 per contract**. The $100 price and multiplier are illustrative; $6.83 is not an observed average dollar trade profit or a return on margin.

**Plain English:** selling collects money today but may require a larger payment later. The research asks whether the average difference remains positive at prices a seller could quote against, before claiming that an actual account can retain it.

## 2. What the measured studies found

The following are **single-option cells**, each a combination of stock, days to expiry, strike-distance bin and put/call side. Means are confirmation-period means averaged across statistically confirmed cells, including cells whose spread-adjusted mean is negative. Counts in different rows overlap and must not be added.

| Cohort | Stocks | Confirmed cells, primary | Positive after spread | Mean edge, primary (% of spot) | Full-history selection: cells / mean edge |
|---|---:|---:|---:|---:|---:|
| Original names, rerun with common strike scale | 32 | 273 | 268 | +0.1309% | 173 / +0.0932% |
| New names outside the original group | 63 | 521 | 517 | +0.0683% | 313 / +0.0470% |
| Recovered delisted/acquired/bankrupt names | 12 | 16 | 16 | +0.2349% | 11 / +0.1585% |
| High-characteristic arm | 72 | 293 | 288 | +0.2393% | 191 / +0.1754% |
| Large-cap control arm | 25 | 170 | 170 | +0.1453% | 62 / +0.0731% |

“Primary” excludes the COVID window during discovery. “Full-history selection” reruns discovery with COVID included, then measures the resulting cells in 2021–2023; it is **not** the whole-period profit of the primary cells. Sources: saved [broader-universe summary][surv-json], [dead-name summary][dead-json] and [characteristic summary][a4-json].

The original battery's **125** confirmed single-option cells and the rerun's **273** are not like-for-like counts. The broader-universe rerun changes the strike scale to $z=\log(K/S_0)/(\mathrm{ATM\ IV}\sqrt{\mathrm{DTE}/365})$ and reruns the original names with that same definition. Here IV is annual implied volatility and DTE is calendar days remaining. [Survivorship study][survivorship]

The new 63-name group had qualifying cells in **58 of 63 stocks**. Recovering dead names strengthens the breadth check, but **8 of the 12 recovered names disappeared before 2021** and therefore cannot provide confirmation-period evidence. “Includes dead names” does not mean every failed company passed an independent later test. [Survivorship study][survivorship] · [Dead-name study][dead-study]

**Plain English:** the finding extends beyond the original successful companies. It still needs a trading rule that could have been chosen at the time, and protection against the large losses that option sellers occasionally face.

### The significance hurdle accounts for searching many cells

Discovery requires at least **200 rows**, an absolute mean/error ratio of at least **3**, and the same sign in **3 of 4 years**. Confirmation requires the same direction in **2 of 3 years**, plus a one-sided probability cutoff that divides a 5% error budget across discovered cells.

The executed code pools single-option and probability cells in that cutoff. For the initial battery, $m=543+291=834$ discovered cells:

```math
p<\frac{0.05}{m}=\frac{0.05}{834}=0.00005995.
```

For the 63 new names, $m=1{,}200+476=1{,}676$, giving **0.00002983**. The single-option result also needs a positive spread-adjusted confirmation mean to support a tradability claim. [Screening code][t6-code]

Bonferroni's division does not require independent cells, but it does require valid underlying probability calculations. Here those use month-clustered standard errors and a normal approximation; dependence remaining across months can still matter. Each cohort/run has its own correction, not one global budget across every historical research attempt. The **200 month-sign-flip null runs** test how many confirmations arise after scrambling monthly directions. A 95th-percentile count of zero is an observed simulation result, not proof of zero false discoveries.

### Several attractive midpoint patterns fail at trading prices

| Study | Recorded result | Interpretation |
|---|---|---|
| Surface cheap-versus-rich reversion | +22.4 basis points of spot at midpoint; −115.9 after spreads per 5-day comparison | A 138.3-basis-point implementation drag eliminates the apparent gain. |
| Delta-hedged volatility premium | Typical long-option midpoint losses of 2–5 basis points per week; round-trip spread costs of 24–116 | The tested short-horizon premium does not survive the spread. |
| Weekend effect | 2.9 basis points of extra put loss; about 55 basis points of one-day round-trip spread cost | Too small relative to transaction friction. |
| Characteristic sorting | Higher IV predicts +0.341 percentage points of seller edge at mid, but −1.230 after spreads, top minus bottom | Expensive-looking options are often expensive to trade. |

A basis point is 0.01 percentage point. These are separate experiments, not components of one portfolio. [Mispricing battery][battery] · [Characteristic study][characteristics]

## 3. Crash risk is large relative to the average edge

The saved crash diagnostic applies the **713 primary confirmed sell cells**, covering **80 stocks**, to **1,289,792 rows** across the full 2017–2023 history. Its row-weighted mean is **+0.0589% of spot**, versus **−0.5437% in 2020**. The worst quote-month mean is **−6.054%**, February 2020. These differ from the table's cell-weighted confirmation means. [Crash result][crash-json]

Let $G$ be the sum of normalized gains outside the COVID window and $L$ the positive magnitude of losses inside it. The saved result gives net sum **75,922.18** and COVID sum **−107,448.51**, all in accumulated per-row percentage-of-spot units:

```math
G=75{,}922.18+107{,}448.51=183{,}370.69,
\qquad
\frac{L}{G}=\frac{107{,}448.51}{183{,}370.69}=58.5963\%.
```

**Plain English:** of every 100 units earned outside the crash window, about 59 were lost by positions overlapping it. The characteristic and control cohorts separately gave back approximately **41.5% and 60.4%**. Takeover jumps were especially damaging to some sold calls. [Characteristic study][characteristics] · [Dead-name study][dead-study]

These sums are **not dollars, annualized returns or account drawdowns**. The diagnostic contains overlapping positions, and its cells were selected using outcomes through 2023. It describes the risk of selected cells retrospectively; it is not a fully chronological, margin-constrained trading test.

## 4. What the realism work now accounts for

The options-edge build was merged and reviewed, with synthetic implementation evidence. It adds the following capabilities. [Build wrap][build-wrap]

| Capability | What landed | What remains incomplete |
|---|---|---|
| Dividends | One validated schedule; declaration availability; ex-date entitlement; pay-date valuation; a dividend-adjusted forward | Real declaration-date source; dividend features in the forecast panel; rate/dividend integration in the Julia chain |
| Cash and settlement | Interest on settled cash; separate premium and exercise settlement delays; dated cash lines and reconciliation | Broker-specific financing, margin and assignment realism |
| Profit attribution | Six components: premium, payout, fees, execution, financing and hedge | Full real-data economic evaluation with correct source inputs |
| Hedge comparison | Daily, periodic and delta-band policies with stock trading costs and terminal closeout | Evidence of a superior policy on the intended real strategy |
| Controls and optimization | Cash/fixed/risk-matched controls; Julia allocation comparisons and pricing-law placebo templates | End-to-end boundary-table wiring for the ablation/placebo templates; real-input economic validation |
| Dispersion | Implied-correlation and cost-break-even calculations | Point-in-time index weights and real empirical evaluation |

### Dividend math with actual committed test values

The schedule uses only events declared by the decision date. An ex-date determines entitlement; the pay date determines when cash arrives. For eligible dividend amounts $D_j$, annual continuously compounded rate $r$, decision time $t$, pay dates $p_j$, stock price $S$, and expiry horizon $T$ in years:

```math
\mathrm{PV}(D)=\sum_j D_j e^{-r(p_j-t)/365},
\qquad F=(S-\mathrm{PV}(D))e^{rT}.
```

The committed **synthetic** test has a $1 dividend paid 30 days after the decision, rate **3.65%**, spot **$50**, and expiry in **110 days**:

```math
\mathrm{PV}(D)=1e^{-0.0365(30/365)}=0.9970045,
\qquad
F=(50-0.9970045)e^{0.0365(110/365)}=49.5450040.
```

Ignoring that dividend would give **$50.5530361**, a **$1.0080321** difference per share in the forward. These are fixture values and arithmetic, not a measured market mispricing. Unknown pay dates cause valuation to refuse; assumed declaration dates must be explicit and flagged. [Dividend tests][dividend-tests] · [Dividend implementation][dividend-code]

**Plain English:** part of a stockholder's value arrives as a cash dividend. Leaving that cash out can make a price move or hedge look like a trading edge.

This omission already matters in the empirical evidence: deep-in-the-money put hedge losses were **13.9 basis points for dividend payers versus 3.4 for non-payers**, a **10.5-basis-point gap**. The study flags a dividend artifact. That difference is not itself a measured correction; the properly dividend-accounted rerun remains necessary. [Mispricing battery][battery]

### Cash timing and a balanced profit ledger

The committed account fixture accrues $10,000 at **3.65%** for **10 days**:

```math
\mathrm{interest}=10{,}000\times0.0365\times\frac{10}{365}=10.00.
```

After a $200 premium settles, the next ten-day accrual on $10,210 is **$10.21**. In a separate settlement fixture, **$200 due later cannot fund a new trade**; a **$500 payable** reduces available funding immediately from **$10,100 to $9,600**. These are synthetic accounting cases, not broker terms. [Account tests][account-tests]

For the six-part identity, let $P$ and $X$ be signed midpoint entry and closing cash, $C_f$ fees, $C_e$ execution cost relative to mid, $A$ financing, and $H$ stock-hedge profit before the separately counted hedge fees, all in dollars:

```math
\Pi=P+X-C_f-C_e+A+H.
```

The implementation refuses a trade attribution outside its configured residual tolerance. Financing has its own account reconciliation: in a committed fixture, **$10 interest − $4 dividend payment = $6 net financing**. A hedge dividend must appear once—inside hedge P&L or as a separate account line. The attribution identity alone cannot detect the same dividend posted to both places. [Attribution implementation][attribution] · [Account tests][account-tests]

**Plain English:** money owed is not money available, and every dollar of profit needs an explanation. Counting the same dividend twice can make a balanced-looking report wrong.

## 5. Current handoff and reproducibility

The latest handoff records 2016 chain, dividend and SOFR-rate acquisition plus a feature re-audit as running; their completion was not recorded at this memo's pinned snapshot. It also records that the holdout is not to be opened yet. Dividends and rates address existing measurement defects; their collection alone does not validate T6's executable profit. [Latest handoff][handoff]

The Python performance wrap records **948 passed, 6 skipped** in the touched checks and faster synthetic timings with unchanged outputs. The later Julia performance commits **`baaf72fb` and `44efdce9` had never been run** in that wrap. Earlier Julia-chain tests passing does not verify those later changes. No test suite was rerun for this editorial memo. [Performance wrap][performance-wrap]

The next recorded actions are to collect and validate the running data jobs, record their results, and verify the Julia changes. The proposed chronological test, fill study and sizing work still require their stated protocol/authorization. They would establish whether a rule chosen using only information available then can retain the premium after capital and implementation constraints; this memo does not authorize or launch them.

**Memo verification:** read the five wrap snapshots, current Path, preregistration and study notes; checked the displayed cohort values against saved JSON; inspected the price/cost and statistical formulas in the saved scripts; recomputed the crash fraction, significance cutoffs, dividend valuation and interest examples. Saved research outcomes were not independently regenerated from raw chains. No protected empirical period was read.

**Reproduction entry points:** `t6_cells.py` implements discovery, confirmation and the month-sign-flip check; `t6_survivorship.py run` invokes it on the validated broader-universe inputs; `scripts/amendment4.py` under the characteristic run owns that extension. These identify historical operations, not permission to rerun them. The original source archive is pinned by manifest prefix `9d0df128`; exact run paths are linked below.

Full SHA-256 identities checked for this memo:

```text
PREREGISTRATION.md
c2fd798eea0173c47039e2196c5f3d4694791b23167e3b519a2bcc53474b70b6
market-calibration/t6_cells.py
d9862c10c647c74869b26ecf465943e7c7aaf5032ed450e2b1fcc7e91a192afc
market-calibration/single_option_costs.py
f37201f2cff58ef68a11dd49a050047a139fa62e75dec4dd8c61ad4322a9a963
survivorship/t6-survivorship-summary.json
8c8cea59f6bd4ba9b6dbc57d6276fc02dcb5033b7c4a32376451e85891aac330
deadnames/out/t6-dead-summary.json
6e7f0218463c8af50fd0159f02ddc537e44c328127aa39396f54c3c918d23370
next94/out/a4-t6-summary.json
c16f36786828edbfe6818e1ccf3782713799a42ca299cc8110f46efc11798019
deadnames/out/crash-b-plus-dead/crash-summary.json
77b578ff41271a4d20eeb52c4e6a41a038c86123d702f237cb5765d55a1583db
```

**Handoff status:** research evidence summarized; candidate economic premium identified; complete real-data implementation and sealed-period confirmation remain outstanding. No deployment or profitability certification is implied.

[path]: https://github.com/gdrusse/dskit/blob/057c2543068cd9a481b9ee95b094248be98800ec/children/index_options/docs/decisioning/path.csv
[handoff]: https://github.com/gdrusse/dskit/blob/057c2543068cd9a481b9ee95b094248be98800ec/children/index_options/docs/RE-ENTRY.md
[mispricing-wrap]: https://github.com/gdrusse/dskit/blob/715db7ab/children/index_options/docs/RE-ENTRY.md
[build-wrap]: https://github.com/gdrusse/dskit/blob/fe030b93/children/index_options/docs/RE-ENTRY.md
[performance-wrap]: https://github.com/gdrusse/dskit/blob/aaed1f21/children/index_options/docs/RE-ENTRY.md
[zoo]: https://github.com/gdrusse/dskit/blob/057c2543068cd9a481b9ee95b094248be98800ec/children/index_options/docs/research/volatility-zoo/2026-12-01-edge-over-market.md
[calibration]: https://github.com/gdrusse/dskit/blob/057c2543068cd9a481b9ee95b094248be98800ec/children/index_options/docs/research/volatility-zoo/2026-12-01-market-calibration-audit.md
[battery]: https://github.com/gdrusse/dskit/blob/057c2543068cd9a481b9ee95b094248be98800ec/children/index_options/docs/research/volatility-zoo/2026-12-01-mispricing-battery.md
[survivorship]: https://github.com/gdrusse/dskit/blob/057c2543068cd9a481b9ee95b094248be98800ec/children/index_options/docs/research/volatility-zoo/2026-12-02-survivorship-100.md
[dead-study]: https://github.com/gdrusse/dskit/blob/057c2543068cd9a481b9ee95b094248be98800ec/children/index_options/docs/research/volatility-zoo/2026-12-02-dead-names-and-crash.md
[characteristics]: https://github.com/gdrusse/dskit/blob/057c2543068cd9a481b9ee95b094248be98800ec/children/index_options/docs/research/volatility-zoo/2026-12-02-characteristic-94.md
[prereg]: /mnt/d/volatility-zoo-wf-20261130/studies/market-calibration/PREREGISTRATION.md
[cost-code]: /mnt/d/volatility-zoo-wf-20261130/studies/market-calibration/single_option_costs.py
[t6-code]: /mnt/d/volatility-zoo-wf-20261130/studies/market-calibration/t6_cells.py
[surv-json]: /mnt/d/volatility-zoo-wf-20261130/studies/survivorship/t6-survivorship-summary.json
[dead-json]: /mnt/d/survivorship-20261201/deadnames/out/t6-dead-summary.json
[a4-json]: /mnt/d/survivorship-20261201/next94/out/a4-t6-summary.json
[crash-json]: /mnt/d/survivorship-20261201/deadnames/out/crash-b-plus-dead/crash-summary.json
[dividend-tests]: https://github.com/gdrusse/dskit/blob/057c2543068cd9a481b9ee95b094248be98800ec/tests/pipeline/test_dividends.py#L117
[dividend-code]: https://github.com/gdrusse/dskit/blob/057c2543068cd9a481b9ee95b094248be98800ec/dskit/pipeline/dividends.py
[account-tests]: https://github.com/gdrusse/dskit/blob/057c2543068cd9a481b9ee95b094248be98800ec/tests/pipeline_libs/test_option_ledger.py
[attribution]: https://github.com/gdrusse/dskit/blob/057c2543068cd9a481b9ee95b094248be98800ec/dskit/pipeline/option_exposure.py

# Build options edge beyond better forecasts

**The strongest next direction is an economic-policy study: identify a reason somebody pays for an options exposure, then determine whether the account can retain that payment after losses, execution, financing and capital constraints.** A superior directional forecast is only one possible advantage. Historical research supports insurance and correlation risk compensation, customer-demand effects, liquidity provision, and better implementation of an existing exposure. None automatically delivers unexplained alpha, and public evidence cannot reveal a quantitative firm's complete proprietary strategy. For this project, the most useful initial combination is a small, bounded options-premium sleeve, honest implementation accounting, and portfolio-level optimization against simple controls. Optimization can improve allocation and reduce waste; it cannot create a missing economic premium. The recommendations below rank **research opportunities by testability and fit**, not by measured profitability.

## Question

How can quantitative firms earn trading profits when forecasting market direction or a terminal distribution is difficult, and which mechanisms could extend the existing options/MIO work? The audience is an independent quantitative researcher with options and optimization infrastructure, rather than a colocated market-making business. The deliverable is a literature synthesis and a falsifiable research agenda. It is not a completed strategy evaluation, a new forecast-selection rule, or an instruction to trade.

The study uses external publications issued through **2023**. Historical findings are labeled as such; contemporary fees, broker margin, execution access, regulations and profitability have not been verified. Current DSKit documentation provides architecture and authority context only. At repository base `24df08cf867b0497ef5fdd0cb6d4137931461961`, the lane note describes the Julia scenario-wealth/CVaR chain as built and synthetically tested, with real-input use still gated. That is useful infrastructure, not evidence of a deployable economic edge.

A0002 continues to govern statistical forecast selection. This separate economic investigation does not use profitability to retune the forecast, replace its primary metric, edit Path rows, change the locked universe, or open protected periods. Its suggested experiments require a separate approved economic protocol before data access or execution. No new empirical study, fit, replay or trading action was performed here.

## Finding: profits come from a payment mechanism

### Risk compensation can exist without superior market timing

An options buyer can rationally pay more for protection than the seller's expected payout because the protection pays in states that matter especially to the buyer. The seller supplies risk-bearing capacity and accepts bad-state losses. Both parties can agree about probabilities. Thus profitable insurance provision does not require consistently predicting tomorrow's direction; it does require adequate pricing of losses, dependence, liquidity and capital.

The historical evidence is substantial but not a contemporary trading recommendation. Bakshi and Kapadia found negative average delta-hedged gains to index-option buyers in their historical sample, interpreting them as a negative volatility risk premium. Coval and Shumway found that market-neutral straddle returns could not be explained by stock beta alone. These results motivate a risk-compensation hypothesis; a delta-neutral seller still bears nonlinear and crash risks. ([Bakshi and Kapadia, 2003](https://people.umass.edu/~nkapadia/docs/Bakshi_and_Kapadia_2003_RFS.pdf); [Coval and Shumway, 2001](https://www.tylergshumway.org/Coval-ExpectedOptionReturns-2001.pdf).)

There is also a plausible payer. Gârleanu, Pedersen and Poteshman's demand-based framework connects option prices to demand for risks that intermediaries cannot hedge completely. Their historical evidence includes substantial end-user demand for index protection. This provides an economic explanation for persistence without asserting that every expensive-looking put is mispriced. Broadie, Chernov and Johannes separately find important jump-risk premia in fitted index-futures-option models. A volatility-only explanation can therefore mislabel compensation for discontinuous losses as alpha. ([Demand-Based Option Pricing, working paper 2005/publication 2009](https://www.nber.org/papers/w11843); [Model Specification and Risk Premia, 2007](https://www.columbia.edu/~mnb2/broadie/Assets/BCJ_jf_2007.pdf).)

**The first practical hypothesis is bounded insurance, not indiscriminate option selling.** A spread bounds contractual expiry loss but pays for its protective wing and can retain substantial intermediate financing risk. Whether any premium survives the long wing, execution and capital charge is the question to investigate. Santa-Clara and Saretto show why this matters: margin requirements restrict positions and can force liquidation at unfavorable times. A smooth premium stream is not evidence that its required capital was measured correctly. ([Good Deals and Margin Calls, 2009](https://www.sciencedirect.com/science/article/pii/S1386418109000123).)

### Relative value changes the forecast, rather than eliminating it

A relative-value strategy predicts a relationship: for example, that index protection is expensive relative to a feasible constituent hedge after residual risks and costs. It need not predict the index level. It still needs a defensible expectation about convergence, risk compensation or implementation savings.

For fixed portfolio weights, the variance identity is

```math
\sigma_I^2=\sum_i w_i^2\sigma_i^2
+2\sum_{i<j}w_iw_j\sigma_i\sigma_j\rho_{ij}.
```

This mathematical identity explains why dispersion involves covariance and correlation. It does not prove that a finite collection of traded straddles replicates a variance swap, or that simply comparing index IV with average stock IV identifies an opportunity. Smile, weights, maturities, jumps and hedge drift all matter. Driessen, Maenhout and Vilkov find a price for correlation risk, but their implementation analysis is an especially useful warning: realistic frictions substantially undermine the apparent trading opportunity. Sparse-basket optimization should therefore start as a **cost-feasibility test**, not as an assumption of easy correlation arbitrage. ([The Price of Correlation Risk, 2009](https://public.econ.duke.edu/~get/browse/courses/201/spr12/DOWNLOADS/WorkingPapers_Now_Published/dmv_jf_09.pdf).)

Skew and term structure deserve the same caution. Kozhan, Neuberger and Schneider find closely related skew and variance premia in their index study; nominally different sleeves can fund the same crisis exposure. Dew-Becker and colleagues distinguish the pricing of immediate variance shocks from news about longer-horizon variance. These results argue against treating all skew or calendar trades as independent carry streams. Different stock-option evidence exists, so the useful question is incremental value after matching common risks, not whether a named premium is universally present. ([The Skew Risk Premium, 2013](https://academic.oup.com/rfs/article-abstract/26/9/2174/1663145?login=false); [The Price of Variance Risk, 2017](https://pure.psu.edu/en/publications/the-price-of-variance-risk/); [Bali and Murray, 2013](https://www.cambridge.org/core/journals/journal-of-financial-and-quantitative-analysis/article/abs/does-riskneutral-skewness-predict-the-crosssection-of-equity-option-portfolio-returns/EEA6370E45B2B3C10139A60A5AEC1DAD).)

Even the sign of a sensible exposure can depend on the setting. Chung and Louis report positive returns for straddles bought before earnings in their study, contrasting with negative unconditional straddle evidence. That abstract-level finding is insufficient to choose a trade, but it refutes a universal prescription to sell event volatility. Likewise, apparent put-call parity gaps can reflect stock-borrow difficulty and financing constraints rather than executable arbitrage. ([Earnings Announcements and Option Returns, 2017](https://pure.psu.edu/en/publications/earnings-announcements-and-option-returns/); [Ofek, Richardson and Whitelaw, 2004](https://www.sciencedirect.com/science/article/pii/S0304405X04000662).)

### Firms also earn revenue by providing a service

Public firm evidence confirms a different business: supplying immediacy and managing inventory at scale. Virtu's 2015 prospectus describes small spreads across substantial trading volume, alongside technology, reconciliation and risk controls. It does not provide a recipe that a small account can reproduce. Budish, Cramton and Shim show why visibly exploitable relationships can become a competition in speed: observing a gap is different from capturing it. For this project, latency-dependent market making is a lower-priority research direction than slower risk allocation. ([Virtu S-1/A, 2015](https://www.sec.gov/Archives/edgar/data/1592386/000104746915008561/a2226568zs-1a.htm); [The High-Frequency Trading Arms Race, 2015](https://www.econ.umd.edu/sites/www.econ.umd.edu/files/pubs/budish-cramton-shim-hft-frequent-batch-auctions.pdf).)

Better execution is more accessible as an incremental objective. Institutional equity research documents how implementation costs depend on the trading process; option-specific research shows that trade timing and short-horizon price information affect measured effective spreads. Neither establishes this account's costs. The applicable inference is to measure execution rather than borrow a universal haircut, and to count unfilled orders as well as favorable fills. ([Frazzini, Israel and Moskowitz, 2018](https://www.aqr.com/Insights/Research/Working-Paper/Trading-Costs); [Muravyev and Pearson, 2020](https://doi.org/10.1093/rfs/hhaa010).)

| Mechanism | Who pays or what improves | Belief still required | Main way apparent profit disappears | Fit for this project |
|---|---|---|---|---|
| Bounded insurance | Protection buyers transfer undesirable risk | Expected loss and capital burden are below compensation | Crash concentration, costly wings, financing or forced closeout | High research priority |
| Dispersion/correlation | Common-crash protection versus constituent exposures | Relative pricing compensates residual joint risk | Many-leg costs, correlation spikes and imperfect hedges | Conditional on a cost screen |
| Skew/tenor allocation | Different preferences and risk horizons | Incremental exposure is worth its price | Same underlying crisis risk counted twice | Later diversification test |
| Replication/surface gaps | Equivalent exposures cost different amounts | All contractual and executable terms truly match | Stale quotes, borrow, dividends, exercise and legging | Useful diagnostic first |
| Hedging/execution improvement | Less cost to deliver the same exposure | Realistic paths and fill behavior | Hidden residual risk or omitted non-fills | High incremental priority |
| Market making | Customers pay for immediacy | Fair value, fills and adverse selection can be managed | Speed disadvantage, inventory losses and infrastructure costs | Low near-term priority |

The table is a synthesis of the evidence, not a measured profitability ranking. A genuine arbitrage requires feasible financing and nonnegative net cashflows across admissible states, with a positive gain in at least one relevant state. A positive average return to bearing crash risk is a different claim. Both can be economically useful; confusing them creates bad sizing decisions.

## Finding: optimization should earn its complexity

### Begin with a fixed opportunity and an explicit cash alternative

The most defensible role for MIO is to choose and size admissible intact structures jointly, accounting for shared risk and scarce capital. A direct options mixed-integer precedent exists in Schyns, Crama and Hübner's multiperiod formulation. Boyd and colleagues' public portfolio framework similarly separates return forecasts from risk, transaction costs and allocation. These are methods for using opportunities, not demonstrations that optimization supplies the opportunities itself. ([Optimal Selection of a Portfolio of Options, 2010](https://cris.maastrichtuniversity.nl/en/publications/optimal-selection-of-a-portfolio-of-options-under-value-at-risk-c/); [Multi-Period Trading via Convex Optimization, 2017](https://stanford.edu/~boyd/papers/cvx_portfolio.html).)

The following is an original **research sketch**, not an approved implementation contract. Let integer vector $x$ describe option structures, $u$ allowable hedge decisions, $p_s$ joint-scenario probabilities, and $W_{T,s}(x,u)$ terminal equity after all instrument cashflows and costs. Starting equity is $W_0$; cash grows by factor $B_T$. A transparent objective is

```math
\max_{x,u}\quad
\sum_s p_s\,[W_{T,s}(x,u)-W_0B_T]
-\lambda\operatorname{CVaR}_{\alpha}(L),
\qquad L_s=W_0B_T-W_{T,s}(x,u).
```

Here $\alpha\in(0,1)$ is a confidence level, so $1-\alpha$ is the upper-loss-tail probability; $\lambda$ is the owner's risk preference. Neither is selected after seeing evaluation results. For scenarios, CVaR has the standard auxiliary representation

```math
\operatorname{CVaR}_{\alpha}(L)=
\min_{\eta,z}\left[\eta+\frac{1}{1-\alpha}\sum_s p_s z_s\right],
\qquad z_s\ge L_s-\eta,\quad z_s\ge0.
```

This representation is computationally useful, including for nonnormal losses. It does not establish the probabilities or protect against omitted states. ([Rockafellar and Uryasev, manuscript 1999/publication 2000](https://sites.math.washington.edu/~rtr/papers/rtr179-CVaR1.pdf).)

The feasible set must include cash/no-trade, observable executable quantity limits, eligible structure and settlement rules, account-specific margin, cash buffers, concentration, and intermediate obligations. For dynamic decisions, scenarios must have an information structure: future hedge decisions cannot use future information, and identical observed histories require identical decisions. A terminal distribution alone supplies neither that structure nor intraperiod margin and exercise paths. This is an additional modeling requirement, not an automatic property of the existing terminal forecast.

Collateral is committed capital, not a permanent expense to subtract twice. Short-option proceeds are not free equity. A bounded expiry payoff does not eliminate margin calls, hedge funding or assignment-driven delivery before expiry. The historical OCC disclosure explains why American exercise, delivery and margin must be represented explicitly; current operational terms still need separate verification. ([OCC, March 2023 edition](https://www.theocc.com/getcontentasset/d1382566-ec98-46e8-8457-8a759e47b3ac/dfc3d011-8f63-43f6-9ed8-4b444333a1d0/march_2023_riskstoc.pdf).)

### Robustness should address a named uncertainty

An alternative is to maximize worst-case expected excess wealth over an ambiguity set $\mathcal P$, subject to a worst-case CVaR budget:

```math
\max_{x,u}\ \inf_{P\in\mathcal P}E_P[W_T-W_0B_T],
\qquad
\sup_{P\in\mathcal P}\operatorname{CVaR}_{\alpha,P}(L)\le R.
```

A Wasserstein set can constrain distributions near an estimated law. Its distance, variable scaling, support and radius all encode substantive choices. Esfahani and Kuhn provide tractability and statistical results under specified assumptions; their guarantees cannot simply be transferred to dependent, changing financial regimes. Robustness against the wrong neighborhood can still miss the relevant crash. ([Data-Driven Distributionally Robust Optimization, 2017/2018](https://link.springer.com/article/10.1007/s10107-017-1172-1).)

Compare a robust portfolio with a smaller nominal portfolio under the same ex-ante risk and capital limits. Otherwise, ordinary de-risking can masquerade as a sophisticated advantage. Expected log wealth is another defensible objective, but it answers a different preference question and requires positive wealth. Research on risk-constrained Kelly highlights that drawdown control needs additional assumptions; an IID repeated-gamble result is not a guarantee for an evolving options market. ([Busseti, Ryu and Boyd, 2016](https://web.stanford.edu/~boyd/papers/pdf/kelly.pdf).)

A useful synthetic consistency check sets the physical law equal to the funded pricing law. Under admissible, integrable, self-financing trading, expected discounted excess gains should then be zero before costs; nonnegative costs cannot create positive expected gains. A simulator that systematically produces profits in that world needs investigation. This is a proposed mathematical placebo, not an assertion that actual market risk premia vanish. Finite simulated samples can still fluctuate, so the check concerns expectation and numerical tolerance rather than requiring every path or sample to lose money.

### Hedging is a distinct source of improvement

Keep option selection fixed and compare a fixed hedge cadence with a transparent no-trade band before considering receding-horizon control or a learned policy. Lower trading cost counts as an improvement only alongside comparable residual risk and funding use. Dynamic trading research shows how costs and signal decay change the target and adjustment speed. Deep Hedging demonstrates flexible policy optimization with frictions, including synthetic examples; it does not demonstrate transferable live alpha. ([Gârleanu and Pedersen, 2013](https://www.aqr.com/Insights/Research/Journal-Article/Dynamic-Trading-With-Predictable-Returns-and-Transactions-Costs); [Bühler et al., original 2018 preprint](https://arxiv.org/html/1802.03042v1).)

The useful escalation is an interpretable baseline, then an identified implementation loss, then a more complex controller that reduces it. Report solver feasibility, optimality bounds, out-of-sample economic outcomes and sensitivity separately. Solving the wrong estimated problem exactly is not an economic advantage.

## Finding: validate the business before widening the search

### Separate four claims and reconcile the account

A distribution can be statistically better without yielding a tradable margin. An economic exposure can carry a premium without establishing forecasting superiority. A portfolio can be theoretically attractive but infeasible at available quotes. A feasible order can still fill adversely. Therefore the research should distinguish **forecast quality, opportunity economics, feasible construction and realized implementation**.

Start from exact cash and position accounting. Reconcile entry and exit payments, exercise/settlement, stock hedges, funding, borrow, dividends, commissions and liquidation to account equity. Then explain the result through market exposure, variance/jump/correlation risks, surface changes and execution. Greek decomposition is a local explanation with interactions and residuals; it must not replace the cashflow identity. Premium received, return on maximum loss, return on committed equity and return on account capital are different denominators.

A midpoint is a reference value, not a fill. A multi-leg package requires coherent timestamps and jointly available size, or an explicit legging model. Count rejection, cancellation, partial-fill and no-fill outcomes. Price improvement conditional on successful fills can be offset by missed opportunities. Financing is part of implementability: Brunnermeier and Pedersen's model explains how funding and trading liquidity can worsen together, precisely when a relative-value position appears cheapest. ([Market Liquidity and Funding Liquidity, 2009](https://w4.stern.nyu.edu/facdir/lpederse/papers/Mkt_Fun_Liquidity.pdf).)

Freeze a limited hypothesis inventory and primary economic outcome before evaluation. Retain failed and abandoned variants, enforce point-in-time availability and label maturity, and estimate uncertainty for overlapping books rather than pretending option legs are independent trials. Deflated Sharpe and probability-of-backtest-overfitting methods diagnose aspects of selection bias; they do not repair leakage, bad fills or omitted costs. They supplement an authorized chronological design and do not replace the project's sealed-period rules. ([Bailey and López de Prado, 2014](https://davidhbailey.com/dhbpapers/deflated-sharpe.pdf); [Bailey et al., 2015 version](https://www.davidhbailey.com/dhbpapers/backtest-prob.pdf).)

### Five proposed studies can fail honestly

The cards below are proposals. They do not select new numerical gates, windows or instruments. Before any execution, the owner would approve the exact data bounds, one primary economic metric, cost/capital assumptions, uncertainty procedure, allowable variants and rejection thresholds. All forecast inputs remain fixed across economic-policy comparisons.

| Priority and question | Treatment and required inputs | Controls and attribution | Observable reason to stop |
|---|---|---|---|
| **1. Does a simple bounded premium survive implementation?** | One small, prespecified liquid structure family; timestamp-valid quotes/size, contract terms, collateral and full cash accounting. Compare valuation marks with defensible executable prices. | Cash; fixed-size rule; same sleeve at matched tail-risk and capital. Separate premium, payout, financing and execution. | Advantage requires midpoint fills, omitted non-fills, unsupported offsets, or unacceptable liquidity stress. |
| **2. Does joint optimization add value?** | Identical opportunity set, frozen forecasts/scenarios and starting holdings. Compare simple allocation, greedy selection, nominal MIO, scaled nominal and robust MIO. | No-trade; equal-risk allocation; matched leverage/crash exposure. Separate selection, sizing, diversification and turnover. Run the synthetic pricing placebo first. | Gain disappears under risk matching, modest input/cost perturbations or feasible quantities; improvement is merely leverage. |
| **3. Can hedge policy reduce waste?** | Hold the option book fixed. Compare fixed cadence, no-trade bands and only later receding-horizon control on identical information paths. | No hedge and conventional hedge; assess both equal-capital and comparable residual-risk cases. Include terminal closeout. | Saving requires future information, larger unbudgeted tail exposure, or unrealistic liquidity. |
| **4. Can sparse dispersion pay for all its legs?** | Point-in-time index weights, coherent component/index quotes, corporate actions, matched maturities and hedge costs. Optimize a limited-component basket. | Deterministic liquid basket and index-only exposure with comparable capital/common-crash risk. Attribute variance, correlation, jumps and mismatch. | Break-even all-in cost is below supportable execution cost; sparse tracking or funding explains the apparent advantage. |
| **5. Does another sleeve diversify anything?** | One predeclared skew or tenor extension, with its own admissible instruments and information clock. | Smaller original sleeve plus extension versus original alone at comparable stress loss and financing capacity. | Incremental value vanishes after common variance/jump risks or merely adds leverage. |

The first card is the entry condition for a larger optimizer study. The second is the closest fit to the existing scenario-wealth/MIO infrastructure. The third targets a potentially useful cost saving without requiring a new directional signal, but needs a validated path model. The fourth has a particularly strong historical case for being rejected on costs. The fifth prevents a growing strategy catalog from disguising one concentrated short-crash trade. Event-volatility and market-making studies remain alternatives, with greater calendar, fill or infrastructure requirements; they are not necessary prerequisites.

### Build a narrow, auditable sequence

The proposed sequence begins with a mechanism card identifying payer, horizon, competing explanation, data needs and failure conditions. A separate economic protocol then fixes the empirical design without changing the forecast lane. Synthetic contract, accounting and financing cases should expose impossible profits before any approved historical analysis. A bounded development study can then compare the agreed controls, retain every attempt, and report both aggregate and period-specific behavior with appropriate uncertainty.

Only a frozen candidate that survives those steps merits a separately approved prospective shadow stage. Shadow operation tests state, decisions and feasibility; it cannot establish actual impact or fill priority. Any live experiment needs its own authority and operational controls. Scaling would depend on demonstrated net behavior and capacity rather than a backtest objective. This sequence is the report's proposed synthesis, not a claim that every firm follows one standardized process.

For DSKit, the most valuable next deliverable is therefore a **small economic-study protocol and accounting contract**, not a larger forecast zoo. It can use the existing architecture once the missing real-input, path-risk and execution contracts are resolved. The research can also conclude that no feasible margin survives. That outcome would save more capital and development time than an optimizer trained to explain away a failed economic premise.

## Sources and evidence limits

The linked works above are primary papers, institutional research records, official disclosure, or a firm's own filing. Researchers verified full texts where accessible and kept several claims at abstract level where access was limited. Demand-Based Option Pricing, The Skew Risk Premium, the Bali–Murray stock-option study, Earnings Announcements and Option Returns, the 2017 variance-risk paper and the 2010 options-MIP study are used only at the level supported by their retrieved primary abstracts. The Muravyev–Pearson main-paper claim relies on its primary indexed abstract, supplemented by the [author-hosted 2020 appendix](https://www.dmurav.com/MuravyevPearson.OptionsTradingCosts.InternetAppendix.pdf). Santa-Clara–Saretto's publication abstract was supplemented by the [earlier full working paper](https://www.anderson.ucla.edu/documents/areas/fac/finance/santa_clara_option.pdf). Detailed unavailable estimates were not inferred.

**Access incident:** one researcher opened the older project note `children/index_options/docs/research/strategy-alternatives/2026-10-11-patchtst-edge-and-harvest.md` for context and unexpectedly encountered references/results from 2024–25. Reading and use stopped. Those values are not reproduced here and were excluded from hypothesis selection and synthesis; underlying result files and datasets were not opened. The study therefore cannot claim zero exposure. Another search exposed metadata/abstract for a later arXiv revision; that revision was excluded. No post-2023 empirical source was adopted for this report.

The remaining limits are consequential: this study has no measured DSKit net return, current broker-cost calibration, current margin verification, live fill evidence or validated capacity estimate. The cited institutional methods do not reveal private signals. Historical compensation does not establish today's accessible opportunity. The work's acceptance result is a sourced, bounded research agenda with explicit falsifiers; implementation and deployment remain separate decisions.

Research receipt: prepared 2026-11-30 for the owner's autonomous study request; repository base `24df08cf867b0497ef5fdd0cb6d4137931461961`. Research notes are retained in `/home/russell/research_notes/Options edge beyond forecasting/`; the standalone report is `/home/russell/reports/Options edge beyond forecasting.md`. This documentation slice adds no code, configuration, market data, forecast metric or Path change.

## Closure evidence

Reviewed candidate: `1f6fd16cea07738cda3e2c8356d0dd82ca4e060b` (base `24df08cf867b0497ef5fdd0cb6d4137931461961`). On 2026-12-01 UTC, GPT-6 `/root/study_factual_review` checked financial reasoning, formulas and six dated primary sources: zero Critical/Major, one Minor F1. GPT-6 `/root/study_scope_review` checked the six-file documentation slice, owner-file identity, journal/archive preservation and boundaries: zero Critical/Major/Minor/Nit. Retained reports: `/home/russell/research_notes/Options edge beyond forecasting/factual_review.md` and `scope_review.md`.

F1 is resolved by the reviewer's agreed notation-only change from `\min_\eta` to `\min_{\eta,z}` in the auxiliary CVaR display. A byte comparison verified that the research body equals the reviewed candidate with exactly that substitution; the standalone copy matches the repository report. This receipt adds evidence only. No hypotheses, economic assumptions, gates or authority changed.

Checks on the reviewed documentation candidate: `tests/docs/test_budgets.py` **4 passed**; `git diff --check` clean. Checks apply to the intentional sparse documentation checkout, not the full repository suite. No model, replay or empirical execution ran. The disclosed later-period exposure and all source-access, contemporary-profitability and execution limitations above remain unchanged.

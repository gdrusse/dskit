# Joint in-the-money outcomes: dependence that moves with the market

Recorded 2026-12-12 by Claude Fable 5.2 from an Opus online search. Literature only; nothing was run on 2023 or later.

## Question

The copula rerun of 2026-12-11 (Path A0014) predicts too few joint in-the-money pairs in 2020 (42,934 against 50,206) and 1.7 to 2.4 times too many in 2021-2023; t and Gaussian copulas score almost the same. How do others model many correlated yes/no outcomes when dependence changes over time and in crashes?

## Finding

- **A static copula over a long window is rarely used alone.** Others tie the outcomes to a common state:
  1. **Factor copulas**: outcomes independent given a market factor (Krupskii and Joe 2013; Oh and Patton 2018). Cheap to simulate. A static one-factor Gaussian failed for CDO tranches.
  2. **Forward-looking correlation** from index against single-stock options (Driessen, Maenhout, Vilkov 2009; Buss and Vilkov 2012; the Cboe implied correlation index). It is biased upward by a risk premium. No paper was found that feeds it into a count of option exercises.
  3. **Time-varying correlation**, e.g. equicorrelation (Engle and Kelly 2012). One pair of parameters; lags a crash onset.
  4. **Asymmetric or regime copulas** (Ang and Chen 2002; Okimoto 2008; Christoffersen et al. 2012). Costly; few crash quarters to fit.
  5. **Credit practice**: a latent common shock inside the single-name probabilities; without it tail losses are understated about tenfold (Duffie et al. 2009).
- **Why t and Gaussian look the same:** the score of one count sees little of the dependence shape. The energy score's power against wrong correlations is "somewhat limited"; variogram scores are "distinctly more discriminative" (Scheuerer and Hamill 2015; re-opened and confirmed).
- **Likely main error (agent's inference, not measured in any paper):** the flat single-stock probabilities, ahead of the copula family. Hamerle and Rösch (2005) find a wrong copula family still gives adequate loss forecasts.
- **Order suggested by the agent:** one-factor copula with the loading scaled by implied correlation or VIX; state-dependent single-stock probabilities; equicorrelation; regime mixture.

**Limits:** most sources were read as abstracts only; Pinson and Tastu (2013) was not opened and is left out; the Oh-Patton abstract confirms the finding but not the model details.

## Sources

- Oh, Patton (2018): https://ideas.repec.org/a/taf/jnlbes/v36y2018i2p181-195.html
- Krupskii, Joe (2013): https://econpapers.repec.org/RePEc:eee:jmvana:v:120:y:2013:i:c:p:85-101
- Engle, Kelly (2012): https://econpapers.repec.org/RePEc:taf:jnlbes:v:30:y:2011:i:2:p:212-228
- Driessen, Maenhout, Vilkov (2009): https://ideas.repec.org/a/bla/jfinan/v64y2009i3p1377-1406.html
- Buss, Vilkov (2012): https://ideas.repec.org/a/oup/rfinst/v25y2012i10p3113-3140.html
- Cboe implied correlation: https://cdn.cboe.com/resources/indices/documents/Implied_Correlation-WhitePaper-v1.0.5.pdf
- Ang, Chen (2002): https://ideas.repec.org/a/eee/jfinec/v63y2002i3p443-494.html
- Okimoto (2008): https://ideas.repec.org/a/cup/jfinqa/v43y2008i03p787-815_00.html
- Christoffersen, Errunza, Jacobs, Langlois (2012): https://econpapers.repec.org/RePEc:oup:rfinst:v:25:y:2012:i:12:p:3711-3751
- Duffie, Eckner, Horel, Saita (2009): https://ideas.repec.org/a/bla/jfinan/v64y2009i5p2089-2123.html
- Scheuerer, Hamill (2015): https://repository.library.noaa.gov/view/noaa/22327
- Hamerle, Rösch (2005): https://www.risk.net/journal-risk/2161124/misspecified-copulas-credit-risk-models-how-good-gaussian

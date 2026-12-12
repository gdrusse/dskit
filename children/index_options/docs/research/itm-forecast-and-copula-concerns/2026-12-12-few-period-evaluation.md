# Judging a forecast on about twelve independent quarters

Recorded 2026-12-12 by Claude Fable 5.2 from an Opus online search, plus one recomputation from saved results. Nothing was run on 2023 or later.

## Question

The accepted forecast (Path A0015) is reported with t = -2.94 for 2020-2022, clustering on 163 expiry dates. Outcomes inside a quarter share one market move. How do others test a gain with so few independent periods?

## Finding

- **Use one value per period.** Cluster-robust errors with few clusters "tend to be too small, sometimes much too small", and there is "no magic number" of clusters (MacKinnon, Nielsen, Webb 2022; re-opened and confirmed; the agent's "12 or fewer" threshold was not found and is dropped). Accepted tools: a plain t-test across the per-period estimates (Ibragimov and Müller 2010), sign-flip tests (Canay, Romano, Shaikh 2017), wild cluster bootstrap with six-point weights.
- **Recomputed here from the saved score** (`runs/itm-forecast/v20261211/score/.../artifacts/rule_2020_2022/paired_score.json`, twelve quarterly values):

| Test on the rule's 2020-2022 gain | Result |
|---|---|
| As reported: equal-year mean, 163 expiry clusters | -0.0058, t -2.94 |
| Equal-quarter mean, t across 12 quarters | -0.0053, t -1.19 |
| Sign-flip test, 12 quarters, two-sided | p = 0.27 |
| Quarters where the rule is worse | 5 of 12 |

  At quarter level the gain is not statistically established. Quarters are themselves an approximation to "independent".
- **Panel forecast tests** exist for common shocks (Qu, Timmermann, Zhu 2024; Akgun et al. 2024); an averaged test can hide gains confined to some periods.
- **Many models tried:** reality check, model confidence set, deflated statistics (White 2000; Hansen, Lunde, Nason 2011; Harvey, Liu, Zhu 2016; Bailey and López de Prado 2014). They need a log of every variant tried.
- **Scoring rule:** conclusions can change across proper rules; log loss punishes confident misses hardest, so a crash quarter dominates (Merkle and Steyvers 2013).
- **Holdout:** a reused holdout loses validity (Dwork et al. 2015); fix the rule first and look once.
- **Power (agent's rough estimate, normal approximation):** an effect this size needs on the order of a hundred or more independent quarters to confirm. The 2023 year (4 quarters) and the sealed two years (8) can catch a large reversal, not confirm the gain.

**Limits:** only the MacKinnon guide was read in full; the rest are abstracts.

## Sources

- MacKinnon, Nielsen, Webb (2022): https://arxiv.org/abs/2205.03285
- Ibragimov, Müller (2010): https://spiral.imperial.ac.uk/entities/publication/651db680-95fd-4163-b596-ae55ddef49aa
- Cameron, Gelbach, Miller (2008): https://www.nber.org/papers/t0344
- Canay, Romano, Shaikh (2017): https://www.econometricsociety.org/doi/10.3982/ECTA13081
- Qu, Timmermann, Zhu (2024): https://econpapers.repec.org/RePEc:eee:intfor:v:40:y:2024:i:3:p:918-941
- Akgun, Pirotte, Urga, Yang (2024): https://openaccess.city.ac.uk/id/eprint/29756/
- White (2000): https://econometricsociety.org/publications/econometrica/browse/2000/09/01/reality-check-data-snooping
- Hansen, Lunde, Nason (2011): https://reinhardhansen.github.io/papers/2011HansenLundeNason-MCS-Econometrica.pdf
- Harvey, Liu, Zhu (2016): https://nber.org/papers/w20592
- Bailey, López de Prado (2014): https://papers.ssrn.com/abstract=2460551
- Merkle, Steyvers (2013): https://ecmerkle.github.io/pub/MerkleSteyvers2013.pdf
- Dwork et al. (2015): https://arxiv.org/abs/1506.02629

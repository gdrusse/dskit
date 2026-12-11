## Question

Do academic or industry studies support what the ITM work found on 2018-2023: the market's probability of finishing
in the money is too high on average in the flagged cells, a correction helps on average but its size and side change
by year, and about 20 fitted corrections did not beat a fixed, shrunken one?

Online search by a Claude Opus 5.5 subagent on 2026-12-11; four abstracts re-read by Claude Fable 5.2 (marked
CHECKED). OPENED = the subagent read the page or abstract; otherwise the claim rests on a search snippet or memory
and is unverified.

## Finding

Mostly supported; two results cut the other way, on a different target.

| Our observation | Literature | Sources |
|---|---|---|
| Risk-neutral probability overstates finishing in the money | Supports; strongest for index puts, weaker for single stocks | Bliss-Panigirtzoglou; Bakshi-Kapadia; Carr-Wu |
| A simple fixed transformation helps on average | Supports, including on single stocks | Fan-Taylor-Sandri (CHECKED); Shackleton-Taylor-Yu |
| Fuller correction for calls than puts | Qualified support: lottery and retail call demand; single-stock variance premium near zero | Boyer-Vorkink; Bryzgalova et al.; Driessen-Maenhout-Vilkov |
| Premium shrinks or flips; a few weeks dominate | Supports (index evidence) | Broadie-Chernov-Johannes (CHECKED); Bollerslev-Todorov; Ilmanen |
| Fitted or rolling corrections lose to fixed shrinkage or equal weights | Supports | Smith-Wallis (CHECKED); Claeskens et al.; Welch-Goyal; Rossi |
| Flagged cells shrink when re-measured | Supports | Andrews-Kitagawa-McCloskey; Harvey-Liu-Zhu; McLean-Pontiff |
| The trees add little | Contradicted for a different target | Bali et al. 2023 |
| Implied minus realized volatility did not help | Contradicted for a different target | Goyal-Saretto (CHECKED) |
| Skew-aware digital did not help | No direct evidence | none found |

- **Checked abstracts.** Fan-Taylor-Sandri: for DJIA stocks the risk transformation of Black-Scholes densities
  "outperforms all others for 87% of the comparisons made using the likelihood criterion". Broadie-Chernov-Johannes:
  the large returns to writing out-of-the-money index puts are statistically insignificant relative to Black-Scholes
  or Heston, from "the extreme sampling uncertainty associated with put returns". Smith-Wallis: the combination
  puzzle "lies in the effect of finite-sample error in estimating the combining weights". Goyal-Saretto: sorting
  stocks on realized minus at-the-money implied volatility gives a significant monthly long-short option return.
- **Against our reading.** Bali et al. report machine-learning gains after costs on single-stock options, and
  Goyal-Saretto a volatility-gap signal; both rank delta-hedged returns across stocks over about 25 years, not the
  level of a probability over 3-5 years. Bliss-Panigirtzoglou find risk aversion varies with volatility, so a fixed
  correction may be suboptimal in principle.
- **Gaps.** No study found of single-stock premia by year for 2020-2022, of single-stock N(d2) calibration, of
  skew-adjusted digitals as forecasts, or a practitioner piece on timing versus sizing beyond AQR's summary.
- **Not tried by us, suggested by the literature.** A winner's-curse-corrected estimate of the flagged-cell premium
  (Andrews et al.); simulating how many years separate the put correction from luck (Broadie et al.); demand
  features such as retail call share and skewness (Bryzgalova et al.; Boyer-Vorkink); a breakdown monitor that
  switches the correction off instead of re-estimating it (Rossi); risk aversion varying with horizon and volatility.

## Sources

- Fan, Taylor, Sandri 2018, J. Futures Markets 38(1), https://eprints.lancs.ac.uk/id/eprint/85884 (CHECKED)
- Broadie, Chernov, Johannes 2009, RFS 22(11), https://econpapers.repec.org/RePEc:oup:rfinst:v:22:y:2009:i:11:p:4493-4529 (CHECKED)
- Goyal, Saretto 2009, JFE 94(2), https://ideas.repec.org/a/eee/jfinec/v94y2009i2p310-326.html (CHECKED)
- Smith, Wallis 2009, OBES 71(3), https://ideas.repec.org/a/bla/obuest/v71y2009i3p331-355.html (CHECKED)
- Bliss, Panigirtzoglou 2001, Chicago Fed WP 01-15, https://econpapers.repec.org/RePEc:fip:fedhwp:wp-01-15 (OPENED, abstract)
- Shackleton, Taylor, Yu 2010, JBF 34(11), https://eprints.lancs.ac.uk/id/eprint/45542 (OPENED)
- Carr, Wu 2009, RFS 22(3), https://ideas.repec.org/a/oup/rfinst/v22y2009i3p1311-1341..html (OPENED, abstract)
- Driessen, Maenhout, Vilkov 2009, JF 64(3), https://ideas.repec.org/a/bla/jfinan/v64y2009i3p1377-1406.html (OPENED)
- Bakshi, Kapadia 2003, RFS 16(2), https://ideas.repec.org/a/oup/rfinst/v16y2003i2p527-566.html (OPENED; index)
- McLean, Pontiff 2016, JF 71(1), CFA digest https://rpc.cfainstitute.org/research/cfa-digest/2016/06/does-academic-research-destroy-stock-return-predictability-digest-summary (OPENED)
- Ang, Israelov, Sullivan, Tummala 2018, AQR, https://www.aqr.com/Insights/Research/White-Papers/Understanding-the-Volatility-Risk-Premium (OPENED, summary page)
- Not opened (snippet or memory): Liu, Shackleton, Taylor, Xu 2007 JBF; Bollerslev, Todorov 2011 JF; Boyer, Vorkink
  2014 JF; Bryzgalova, Pavlova, Sikorskaya 2023 JF; Claeskens, Magnus, Vasnev, Wang 2016 IJF; Welch, Goyal 2008 RFS;
  Rossi 2013 Handbook of Economic Forecasting; Bali, Beckmeyer, Moerke, Weigert 2023 RFS; Harvey, Liu, Zhu 2016 RFS;
  Andrews, Kitagawa, McCloskey 2024 QJE; Ilmanen 2011, 2012; Fallon, Park, Yu 2015 FAJ.

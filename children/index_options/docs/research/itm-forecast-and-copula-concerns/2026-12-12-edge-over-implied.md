# Edge over option-implied probabilities: what others do

Recorded 2026-12-12 by Claude Fable 5.2 from an Opus online search. Literature only; nothing was run on 2023 or later.

## Question

The accepted forecast (Path A0015) gains about 0.006 log loss over the baseline in 2020-2022; the smile alone gets about 0.004; the gain fails in the 2020Q1 crash and is near zero in 2022. How do others turn option-implied probabilities into real-world ones, and how much gain is realistic?

## Finding

- **Small, regime-dependent gains are the normal result.** Every paper opened finds option-implied densities beat historical ones, with a modest extra gain from a correction. None reports log-score gains for single-stock in-the-money probabilities, so "our size is typical" is an inference.
- **Standard method: a 2-3 parameter correction** (power-utility kernel or beta calibration) fitted on outcomes. On Dow Jones single stocks this was the most accurate method in 87% of likelihood comparisons (Fan, Taylor, Sandri 2017; abstract re-opened and confirmed). Its parameters drift with volatility (Bliss and Panigirtzoglou 2004).
- **Blending** the corrected density with a historical one is preferred for the index (Liu et al. 2007).
- **Machine learning** finds a real but small cross-sectional signal in option returns, mostly from option-based features (Bali et al. 2023). That is return prediction, not probability calibration.
- **Ross recovery fails empirically** (Jackwerth and Menner 2020; confirmed). Not worth trying.
- **Single stocks leave less room than the index:** smaller variance premia, less skew (Carr and Wu 2009; Bakshi, Kapadia, Madan 2003).
- **Why it fails in crashes:** a correction that removes the risk premium loses exactly when the premium pays. Risk-adjusted forecasts also weakened in 2007-09 (Kostakis et al. 2011).

**Proposed check (needs the owner's word, since it is a new study on 2018-2022):** fit the 2-3 parameter calibration of the smile probability and compare it with the boosted model. If they match, the 46 features add little.

**Limits:** abstracts only for Liu, Bliss, Carr-Wu and Driessen; the Bank of England paper could not be read; a Goyenko-Zhang paper could not be found.

## Sources

- Bliss, Panigirtzoglou (2004): https://www.chicagofed.org/~/media/publications/working-papers/2001/wp2001-15r3-pdf.pdf
- Liu, Shackleton, Taylor, Xu (2007): https://ideas.repec.org/a/eee/jbfina/v31y2007i5p1501-1520.html
- Fan, Taylor, Sandri (2017): https://cronfa.swan.ac.uk/Record/cronfa33240/Details
- Fackler, King (1990): https://ideas.repec.org/a/oup/ajagec/v72y1990i1p73-83..html
- Jackwerth, Menner (2020): https://econpapers.repec.org/RePEc:eee:jfinec:v:137:y:2020:i:3:p:723-739
- Carr, Wu (2009): https://ideas.repec.org/a/oup/rfinst/v22y2009i3p1311-1341..html
- Bakshi, Kapadia, Madan (2003): https://ideas.repec.org/a/oup/rfinst/v16y2003i1p101-143.html
- Driessen, Maenhout, Vilkov (2009): https://ideas.repec.org/a/bla/jfinan/v64y2009i3p1377-1406.html
- Bali, Beckmeyer, Moerke, Weigert (2023): https://www.cfr-cologne.de/download/workingpaper/cfr-21-08.pdf
- Kostakis, Panigirtzoglou, Skiadopoulos (2011): https://econpapers.repec.org/RePEc:inm:ormnsc:v:57:y:2011:i:7:p:1231-1249

# Flat in-the-money probabilities: what others do

Recorded 2026-12-12 by Claude Fable 5.2 from an Opus online search. Literature only; nothing was run on 2023 or later.

## Question

The accepted forecast (Path A0015) says 12-16% of options finish in the money every quarter, while the real share ran from 3% to 27% (2020-2022). Is that a defect, and what do other quants do about it?

## Finding

- **Expected, not a defect.** One market move decides most of a quarter's outcomes. A forecast fitted on pooled history is then right on average over time and flat from quarter to quarter. Credit risk calls this a through-the-cycle forecast (Heitfield 2004). In Vasicek (2002) the realised rate follows the common factor even when every single probability is right.
- **Tracking the quarter would need a forecast of the market move.** Published evidence for that is weak and contested: Welch and Goyal (2008) against it; Bollerslev, Tauchen and Zhou (2009) find the variance risk premium predicts returns, most at the quarterly horizon.
- **Approaches in use**, cheapest first:
  1. Judge it as a through-the-cycle forecast: ranking inside each quarter, one value per quarter, tests built for few periods.
  2. Add market-state inputs (variance risk premium, index skew). The smile probability already holds the volatility level, so any gain must come from the premium (agent's inference).
  3. Forecast each stock given the index move, then average over a real-world index distribution (Vasicek style). Gives coherent scenarios; the quarterly mean stays flat unless that distribution moves.
  4. A latent common factor updated over time (Duffie et al. 2009) or adaptive conformal recalibration (Gibbs and Candès 2021). Feedback arrives only at expiry, so it would lag the shock (agent's inference).
  5. A per-quarter intercept in training, set to its mean at forecast time. Cleans the model; adds no quarter-to-quarter movement.

**Checked:** the Bollerslev and Gibbs abstracts were re-opened and confirm the claims. **Not checked:** Tasche's default-count figures (PDF unreadable), so they are left out. No study was found for single-stock option outcomes; the credit analogy is a transfer.

## Sources

- Gneiting, Balabdaoui, Raftery (2007): https://sites.stat.washington.edu/people/raftery/Research/PDF/Gneiting2007jrssb.pdf
- Vasicek (2002): https://www.maths.univ-evry.fr/pages_perso/crepey/Credit/Vasicek.pdf
- Duffie, Eckner, Horel, Saita (2009): https://www.darrellduffie.com/uploads/1/4/8/0/148007615/duffieecknerhorelsaita2009.pdf
- Heitfield (2004): https://www.fields.utoronto.ca/programs/cim/03-04/PRMIA/rating_philosophy_and_Basel_II.pdf
- Tasche (2003): https://arxiv.org/abs/cond-mat/0305038
- Welch, Goyal (2008): https://econpapers.repec.org/RePEc:oup:rfinst:v:21:y:2008:i:4:p:1455-1508
- Bollerslev, Tauchen, Zhou (2009): https://econpapers.repec.org/RePEc:oup:rfinst:v:22:y:2009:i:11:p:4463-4492
- Gibbs, Candès (2021): https://arxiv.org/abs/2106.00170

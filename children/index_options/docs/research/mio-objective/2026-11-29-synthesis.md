## Question

What should the index_options MIO optimize, given the owner's goal (29 November 2026): maximize profit over an indefinite horizon, solving the MIO again and again, starting simple: CVaR and the stage-11 joint scenario simulator defined inside the MIO, no other constraints for now, and a Kelly version if the research supports it. Does an automated LaTeX → Julia build exist?

Research by a Claude Fable 5.2 agent, two rounds (first round recommended a loss-capped, haircut expected profit with the existing constraints; the owner redirected to the minimal form below). Nothing was run; no data dated 2024 or later and no sealed data were read.

## Finding

**Objective.** For rolling solves with reinvestment, expected log wealth (Kelly) maximizes the long-run growth rate (Kelly 1956; Breiman 1961; Algoet and Cover 1988). Maximizing expected profit per solve under reinvestment stakes whatever the constraints allow; expected wealth is highest, typical wealth goes toward zero. Full Kelly on estimated probabilities is too aggressive (MacLean, Thorp and Ziemba 2010), and our mean edge is weak (`docs/memos/2026-10-30-mio-expected-calibration.md`). CVaR fits as a constraint: log objective plus a tail cap is the risk-constrained Kelly program (Busseti, Ryu and Boyd 2016), with the cap β in place of the Kelly fraction.

**Minimal formulation at solve day d** (proposal; not approved).

- Sets: cells g = (n,ρ) ∈ C[d] (at most 256); scenarios ω ∈ Ω, N = |Ω|; contracts (i,j,k,n,t), side i ∈ {b,s}, type j ∈ {c,p}, strike k ∈ K[j,n,t], expiry t = t[n,ρ|d]; tangent points r ∈ R (Kelly only).
- Simulator (stage 11): ξ[g,ω] ~ N(0,1) independent; rad[ω] ~ χ²(ν̂[d]); w̃[·,ω] = St[ν̂[d]](L[d]·ξ[·,ω]·√(ν̂[d]/rad[ω])), or Φ(L[d]·ξ[·,ω]) at ν̂[d] = ∞; p̃[n,t,ω] = Ψ̂⁻¹[n,t](Γ̂⁻¹[n,ρ,d](w̃[n,ρ,ω])); V[c,…,ω] = m·max(p̃ − s, 0), V[p,…,ω] = m·max(s − p̃, 0), m = 100.
- Given: premium C (m·ask to buy, m·bid to sell), fee F; profit of one new contract π[b,…,ω] = V − C − F, π[s,…,ω] = C − V − F; cash B[d]; held book's expiry value H[ω]; wealth w0 = B[d] + (1/N)·Σ[ω] H[ω]; tail level α; allowed tail loss β (fraction of w0); tangent points y[r] > 0.
- Decisions: x[i,j,k,n,t] integer ≥ 0; η free; z[ω] ≥ 0; u[ω] free (Kelly only).
- Derived: W[ω] = B[d] + H[ω] + Σ π[·,ω]·x[·]; CVaR = η + (1/((1−α)·N))·Σ[ω] z[ω].
- CVaR rows (Rockafellar–Uryasev 2000): z[ω] ≥ (w0 − W[ω]) − η for all ω; CVaR ≤ β·w0.
- Objective E: maximize (1/N)·Σ[ω] W[ω] − w0.
- Objective K: maximize (1/N)·Σ[ω] u[ω] with u[ω] ≤ ln y[r] + (W[ω]/w0 − y[r])/y[r] for all ω, r (tangent outer approximation of ln; a MILP on HiGHS).

Left open on purpose: E is bounded only by the CVaR row; with no reserve rows, a short option beyond the furthest sampled price costs nothing (the z = −3 precedent, ADR-0327 addendum), so a large N is the only defence until constraints return. Solve time is unmeasured.

**Relation to ADR-0299.** The current fractional Kelly (CRRA, γ = 1/0.75) uses 17 basket scenarios plus a per-name variance charge and an uncertified local search (`docs/memos/2026-11-17-mio-formulation.md`, section 5). With joint scenarios the name risk is already in W[ω], and the tangent MILP returns a bound and gap. The exponential-cone route needs Pajarito or MOSEK; `julia/DskitJuMP` carries only HiGHS.

**LaTeX → Julia.** No automated build exists. ADR-0329 (accepted 27 November, on origin/main) gives a seven-section formulation template and a JSON declaration validator (`dskit/pipeline/formulation.py`); it checks symbols, scopes and dependencies and never parses formulas; Julia generation is separate work. JuMP programs are hand-written `Program` subtypes in `julia/DskitJuMP/src/programs/` (ADR-0328). The copula sampler `julia/DskitCopulas` is on branch `codex/t-copula-20261127`, not main.

**Open owner questions.** First build (E with CVaR then K; K directly; E only). Kelly form (log plus CVaR cap; CRRA as ADR-0299; full log, CVaR reported). Log in JuMP (tangents on HiGHS; exponential cone). LaTeX → Julia (ADR-0329 declaration plus hand-written program; commission a generator first). α, β, N (fixed by convention, e.g. α = 0.95; tuned on 2019–2023).

## Sources

- ADR-0299, ADR-0327 (decision 4, addenda 1–3), ADR-0328, ADR-0329 in `docs/architecture/decision-log.md` (origin/main).
- `children/index_options/docs/memos/2026-11-17-mio-formulation.md`, `2026-10-30-mio-expected-calibration.md`.
- `children/index_options/docs/explanations/mio-forecast-to-scenarios.tex` (branch `worktree-mio-copula-20261126`), stages 10–11.
- Kelly (1956); Breiman (1961); Algoet and Cover (1988); MacLean, Thorp and Ziemba (2010); Busseti, Ryu and Boyd (2016); Rockafellar and Uryasev (2000). Papers cited from memory, not re-fetched.

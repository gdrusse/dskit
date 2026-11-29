# Generated from declaration 'tiny' (sha256 277096f0105864596de5d894792e9cb6304109e58a2e7d3ebb4d3b2fe24ca7a0). Do not edit.
reference_M(env, g) = (env.M_cut[g] + count((env.settled_cell[j] == g) for j in 1:env.size_J))

reference_A(env, g, q) = (env.A_cut[g, q] + count(((env.settled_cell[j] == g) && (env.settled_u[j] <= env.theta[q])) for j in 1:env.size_J))

reference_Gamma(env, g, q) = ((env.A_next[g, q] + (env.zeta * env.theta[q])) / (env.M_next[g] + env.zeta))

"""The inputs of every reference at one traced cutoff: its two copies, the rows a record gained, the settings."""
function conformance_env(entry, settings)
    rows_H = DskitChain.appended_rows(entry, :H)
    return (; M_cut = entry.cut.M.values, settled_cell = [r.g for r in rows_H], size_J = length(rows_H), A_cut = entry.cut.A.values, settled_u = [r.u for r in rows_H], theta = settings.theta, A_next = entry.next.A.values, zeta = settings.zeta, M_next = entry.next.M.values)
end

"""Each elementwise assign: the step that makes it, the state it writes and its reference."""
const CONFORMANCE_CHECKS = ((:count, :M, reference_M), (:count, :A, reference_A), (:map, :Gamma, reference_Gamma))

"""Every reference against the kernel's value at every cutoff of `run.trace`: `(; failures, comparisons)`."""
conformance_failures(run) =
    DskitChain.check_references(run.trace, STEPS, CONFORMANCE_CHECKS, entry -> conformance_env(entry, run.settings))

function declared_conformance(run)
    @testset "declared chain tiny" begin
        @test [s.label for s in STEPS] == ["1", "2", "6", "7", "3", "4", "5", "5a", "8a", "8", "9", "11"]
        @test [s.id for s in STEPS] == [:observe, :preprocess, :refit, :forecast, :settle, :count, :map, :admit, :centre, :copula, :scenarios, :solve]
        @test [(tick.next, s.id) for tick in run.ticks for s in STEPS if s.owner isa Local && DskitChain.fires(s.trigger, tick)] == run.log
        for (step, home, name) in (("settle", DskitChain, "settle!"), ("count", DskitChain, "count!"), ("map", DskitChain, "remap!"), ("admit", DskitChain, "admit!"), ("centre", run.kernels, "centre_cells!"), ("copula", run.kernels, "copula_fit!"), ("scenarios", run.kernels, "draw_scenarios!"), ("solve", run.kernels, "size_book!"),)
            @test isdefined(home, Symbol(name))
        end
        @test [s.retire for s in STATE] == [Never(), Never(), WhenSettled(), WhenNoKey(:pending, 1), Never(), Never()]
        @test conformance_failures(run).failures == String[]
        @testset "programs" begin
            @test DskitJuMP.param_names(DeclaredTinyMean()) isa Tuple
            @test DskitJuMP.param_names(DeclaredTinyEnvelope()) isa Tuple
        end
    end
end

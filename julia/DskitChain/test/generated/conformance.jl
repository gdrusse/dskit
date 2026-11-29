# Generated from declaration 'tiny' (sha256 79a7e314c0f9c841646e857f236734e0ef215fe8faee1d25cd7ff22332191514). Do not edit.
reference_M(env, g) = (env.M_cut[g] + sum(((env.settled_cell[j] == g) ? 1 : 0) for j in 1:env.size_J))

reference_A(env, g, q) = (env.A_cut[g, q] + sum((((env.settled_cell[j] == g) && (env.settled_u[j] <= env.theta[q])) ? 1 : 0) for j in 1:env.size_J))

reference_Gamma(env, g, q) = ((env.A_next[g, q] + (env.zeta * env.theta[q])) / (env.M_next[g] + env.zeta))

function declared_conformance(run)
    @testset "declared chain tiny" begin
        @test [s.label for s in STEPS] == ["1", "2", "6", "7", "3", "4", "5", "5a", "8a", "8", "9", "11"]
        @test [s.id for s in STEPS] == [:observe, :preprocess, :refit, :forecast, :settle, :count, :map, :admit, :centre, :copula, :scenarios, :solve]
        @test [(t, s.id) for (t, tick) in enumerate(run.ticks) for s in STEPS if s.owner isa Local && DskitChain.fires(s.trigger, tick)] == run.log
        for (step, home, name) in (("settle", DskitChain, "settle!"), ("count", DskitChain, "count!"), ("map", DskitChain, "remap!"), ("admit", DskitChain, "admit!"), ("centre", run.kernels, "centre_cells!"), ("copula", run.kernels, "copula_fit!"), ("scenarios", run.kernels, "draw_scenarios!"), ("solve", run.kernels, "size_book!"),)
            @test isdefined(home, Symbol(name))
        end
        for case in get(run.cases, :M, ())
            @test isapprox(reference_M(case.env, case.at...), case.actual)
        end
        for case in get(run.cases, :A, ())
            @test isapprox(reference_A(case.env, case.at...), case.actual)
        end
        for case in get(run.cases, :Gamma, ())
            @test isapprox(reference_Gamma(case.env, case.at...), case.actual)
        end
        @testset "programs" begin
            @test DskitJuMP.param_names(DeclaredTinyMean()) isa Tuple
            @test DskitJuMP.param_names(DeclaredTinyEnvelope()) isa Tuple
        end
    end
end

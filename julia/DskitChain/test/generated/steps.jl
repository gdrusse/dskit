# Generated from declaration 'tiny' (sha256 baea616bc78d6a1f275d572d64a76bf268ed9d6bfb855fe1119ba2be10d91b70). Do not edit.
const STEPS = (
    StepSpec(:observe, "1", "1", EveryCutoff(), External(), (), (:observations,)),
    StepSpec(:preprocess, "2", "2", EveryCutoff(), External(), (), ()),
    StepSpec(:refit, "6", "6", AtPeriodStart(:quarter), External(), (), ()),
    StepSpec(:forecast, "7", "7", EveryCutoff(), External(), (), (:forecasts,)),
    StepSpec(:settle, "3", "3", AtSettlement(), Local(), ((:pending, :cut), (:Gamma, :cut)), (:H, :hmax)),
    StepSpec(:count, "4", "4", AtSettlement(), Local(), ((:M, :cut), (:A, :cut), (:H, :next)), (:M, :A)),
    StepSpec(:map, "5", "5", EveryCutoff(), Local(), ((:M, :next), (:A, :next)), (:Gamma,)),
    StepSpec(:admit, "5a", "5a", EveryCutoff(), Local(), ((:Gamma, :next),), (:pending,)),
    StepSpec(:centre, "8a", "8a", AtSolve(), Local(), ((:H, :next),), ()),
    StepSpec(:copula, "8", "8", AtSolve(), Local(), ((:H, :next),), ()),
    StepSpec(:scenarios, "9", "9", AtSolve(), Local(), ((:Gamma, :next),), ()),
    StepSpec(:solve, "11", "11", AtSolve(), Local(), (), ()),
)

step!(::Val{:settle}, view, tick, env) = settle_rows!(view, tick, env)
step!(::Val{:count}, view, tick, env) = count_rows!(view, tick, env)
step!(::Val{:map}, view, tick, env) = map_values!(view, tick, env)
step!(::Val{:admit}, view, tick, env) = admit_rows!(view, tick, env)
step!(::Val{:centre}, view, tick, env) = centre_cells!(view, tick, env)
step!(::Val{:copula}, view, tick, env) = copula_fit!(view, tick, env)
step!(::Val{:scenarios}, view, tick, env) = draw_scenarios!(view, tick, env)
step!(::Val{:solve}, view, tick, env) = size_book!(view, tick, env)

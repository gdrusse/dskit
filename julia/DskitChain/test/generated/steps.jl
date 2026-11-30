# Generated from declaration 'tiny' (sha256 fb0a123b2b12b3aca3ceca929e7869cee05c456819b167aeea2dd67002cf701e). Do not edit.
const STEPS = (
    StepSpec(:observe, "1", "1", EveryCutoff(), External(), (), (:sessions, :settlements, :offers)),
    StepSpec(:preprocess, "2", "2", EveryCutoff(), External(), (), ()),
    StepSpec(:refit, "6", "6", AtPeriodStart(:quarter), External(), (), ()),
    StepSpec(:forecast, "7", "7", EveryCutoff(), External(), (), (:forecasts,)),
    StepSpec(:settle, "3", "3", AtSettlement(), Local(), ((:pending, :cut), (:Gamma, :cut), (:hmax, :cut)), (:H, :hmax)),
    StepSpec(:count, "4", "4", AtSettlement(), Local(), ((:M, :cut), (:A, :cut)), (:M, :A)),
    StepSpec(:map, "5", "5", EveryCutoff(), Local(), ((:M, :next), (:A, :next)), (:Gamma,)),
    StepSpec(:admit, "5a", "5a", EveryCutoff(), Local(), (), (:pending,)),
    StepSpec(:centre, "8a", "8a", AtSolve(), Local(), ((:H, :next), (:M, :next), (:hmax, :next)), ()),
    StepSpec(:copula, "8", "8", AtSolve(), Local(), ((:H, :next), (:pending, :next)), ()),
    StepSpec(:scenarios, "9", "9", AtSolve(), Local(), ((:Gamma, :next), (:pending, :next)), ()),
    StepSpec(:solve, "11", "11", AtSolve(), Local(), (), ()),
)

step!(::Val{:settle}, view, tick, env) = DskitChain.settle!(view, tick, env)
step!(::Val{:count}, view, tick, env) = DskitChain.count!(view, tick, env)
step!(::Val{:map}, view, tick, env) = DskitChain.remap!(view, tick, env)
step!(::Val{:admit}, view, tick, env) = DskitChain.admit!(view, tick, env)
step!(::Val{:centre}, view, tick, env) = DskitChain.centre!(view, tick, env)
step!(::Val{:copula}, view, tick, env) = DskitChain.refit_copula!(view, tick, env)
step!(::Val{:scenarios}, view, tick, env) = DskitChain.scenarios!(view, tick, env)
step!(::Val{:solve}, view, tick, env) = DskitChain.solve!(view, tick, env)

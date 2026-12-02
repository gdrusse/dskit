"""
    MioChain

The index_options chain of ADR-0334 addendum 1 in Julia: the state, steps, boundary tables and
programs generated from children/index_options/configs/mio-chain.json (src/generated, never
edited by hand) and the child's option book. Every kernel is DskitChain's; this package holds
no update rule of its own.

A run starts only through the launcher (`python -m dskit.pipeline.libs.jump run <config>`),
whose entry is `using MioChain; exit(MioChain.main())`.
"""
module MioChain

using Dates
using DskitChain
import DskitChain: step!
import DskitJuMP
import JuMP

include("generated/state.jl")
include("generated/steps.jl")
include("generated/boundary.jl")
include("generated/program.jl")
include("option_book.jl")

export OptionBook, Payoff, CallPayoff, PutPayoff, Side, Buy, Sell, payoff, side_profit

function __init__()
    DskitChain.register_task!("chain", DskitChain.ChainRun(CHAIN, initial_state))
    register_declared_programs!()
    DskitChain.register_book!("option_book", option_book)
end

"""The batch entry: DskitChain's `main` with this package's chain, programs and book registered."""
main(args::AbstractVector{<:AbstractString}=ARGS) = DskitChain.main(args)

end # module

# The child's scenario book (ADR-0334 addendum 1, item 3): each quote of the tick's quote table
# gives a buy contract at the ask and a sell contract at the bid, held to expiry. The option type
# and the side are types; each has one method, so nothing branches on a kind or a side.

"""An option's payoff rule at expiry: one method `payoff(kind, value, strike, multiplier)` per type."""
abstract type Payoff end

"""A call: the expiry price above the strike, per share."""
struct CallPayoff <: Payoff end

"""A put: the strike above the expiry price, per share."""
struct PutPayoff <: Payoff end

"""
    payoff(kind, value, strike, multiplier)

The payoff of one contract at the expiry price `value`: the per-share payoff of `kind` times the
shares one contract delivers.
"""
function payoff end

payoff(::CallPayoff, value::Real, strike::Real, multiplier::Real) = max(value - strike, 0.0) * multiplier
payoff(::PutPayoff, value::Real, strike::Real, multiplier::Real) = max(strike - value, 0.0) * multiplier

"""The option types of the quote table's `kind` field, by value."""
const PAYOFFS = Dict{String,Payoff}("call" => CallPayoff(), "put" => PutPayoff())

"""The payoff rule of `kind`; refuses (`bad_data`) a kind the table does not know, naming it."""
function payoff_of(kind::AbstractString)
    rule = get(PAYOFFS, kind, nothing)
    rule === nothing && DskitJuMP.refuse("bad_data", "quote kind $(repr(kind)) is not one of $(sort!(collect(keys(PAYOFFS))))")
    return rule
end

"""One side of a quote: one method each of `side_profit`, `displayed` and `side_name`."""
abstract type Side end

"""Buy at the ask."""
struct Buy <: Side end

"""Sell at the bid."""
struct Sell <: Side end

"""The two sides every quote gives, in contract order."""
const SIDES = (Buy(), Sell())

"""
    side_profit(side, payoff, q, fee, multiplier)

The profit of one contract of `side` on the quote `q` held to expiry with `payoff`: to buy, the payoff
less the ask cost and the fee; to sell, the bid proceeds less the payoff and the fee.
"""
function side_profit end

side_profit(::Buy, payoff::Real, q, fee::Real, multiplier::Real) = payoff - q.ask * multiplier - fee
side_profit(::Sell, payoff::Real, q, fee::Real, multiplier::Real) = q.bid * multiplier - payoff - fee

"""The displayed size of `side` on the quote `q`, the most contracts it can fill: the ask size to buy, the bid size to sell."""
function displayed end

displayed(::Buy, q) = Int(q.ask_size)
displayed(::Sell, q) = Int(q.bid_size)

"""The side's word in a contract label."""
function side_name end

side_name(::Buy) = "buy"
side_name(::Sell) = "sell"

"""
    OptionBook(table, fee)

The book of the quote table `table` (its declared id) with the fee per contract `fee`.
"""
struct OptionBook <: DskitChain.ScenarioBook
    table::Symbol
    fee::Float64
end

"""The keys of the book's config object (default deny; `notes` allowed)."""
const BOOK_KEYS = ("name", "table", "fee_per_contract")

"""The option book of the config object `spec` ({name, table, fee_per_contract}); refuses (`bad_config`) another shape."""
function option_book(spec)
    for key in keys(spec)
        (key in BOOK_KEYS || key == DskitChain.NOTES_KEY) ||
            DskitJuMP.refuse("bad_config", "unknown key settings.book.$(key)")
    end
    table, fee = get(spec, "table", nothing), get(spec, "fee_per_contract", nothing)
    table isa String || DskitJuMP.refuse("bad_config", "settings.book.table must be a table id")
    (fee isa Real && !(fee isa Bool) && isfinite(fee) && fee >= 0) ||
        DskitJuMP.refuse("bad_config", "settings.book.fee_per_contract must be a finite number >= 0")
    return OptionBook(Symbol(table), Float64(fee))
end

"""
    profit_matrix(book::OptionBook, values, tick)

Two contracts per quote of the tick's quote table whose cell has scenario values (buy, then
sell), in table order: the profit of one contract in each scenario at the cell's scenario price,
and the displayed size as its bound.
"""
DskitChain.profit_matrix(book::OptionBook, values::DskitChain.ScenarioValues, tick) =
    contract_matrix(book, values, tick, identity, book.fee)

"""Both sides of the quote `q` at its mid, (bid + ask) / 2: the placebo's reference price (all `side_profit` reads)."""
at_mid(q) = (mid = (q.bid + q.ask) / 2; (bid=mid, ask=mid))

"""
    reference_profit_matrix(book::OptionBook, values, tick)

The placebo's reference (ADR-0338): the contracts of `profit_matrix`, in the same order and with
the same bounds, each priced at its quote's mid with no fee.
"""
DskitChain.reference_profit_matrix(book::OptionBook, values::DskitChain.ScenarioValues, tick) =
    contract_matrix(book, values, tick, at_mid, 0.0)

"""The book's contracts with each quote taken through `quoted` and the fee `fee` per contract (see `profit_matrix`)."""
function contract_matrix(book::OptionBook, values::DskitChain.ScenarioValues, tick, quoted, fee::Float64)
    haskey(tick.tables, book.table) ||
        DskitJuMP.refuse("bad_data", "the solve at $(tick.next) has no $(book.table) table")
    row_of = Dict(g => i for (i, g) in enumerate(values.cells))
    quotes = [q for q in tick.tables[book.table] if haskey(row_of, q.cell)]
    n = size(values.values, 2)
    contracts, upper = String[], Int[]
    profit = Matrix{Float64}(undef, 2 * length(quotes), n)
    for (i, q) in enumerate(quotes)
        rule, row = payoff_of(q.kind), row_of[q.cell]
        price = n == 0 ? nothing : quoted(q)  # zero scenarios: `quoted` is never called
        for (j, side) in enumerate(SIDES)
            c = 2 * (i - 1) + j
            push!(contracts, "$(q.cell) $(q.kind) $(q.strike) $(side_name(side))")
            push!(upper, displayed(side, q))
            contract_row!(profit, c, values.values, row, side, rule, q.strike, q.multiplier, price, fee)
        end
    end
    return (contracts=contracts, profit=profit, upper=upper)
end

"""
    contract_row!(profit, c, values, row, side, rule, strike, multiplier, price, fee)

Fill row `c` of `profit`, one contract of `side` on a quote priced `price` (the quote through
`quoted`), in each scenario `s` from the cell's scenario price `values[row, s]`: `contract_matrix`'s
inner loop behind a function barrier, so the quote's fields (read from an untyped table) are
concrete here.
"""
function contract_row!(profit::Matrix{Float64}, c::Int, values::Matrix{Float64}, row::Int, side::Side,
                       rule::Payoff, strike, multiplier, price, fee::Float64)
    for s in axes(profit, 2)
        profit[c, s] = side_profit(side, payoff(rule, values[row, s], strike, multiplier), price, fee, multiplier)
    end
    return profit
end

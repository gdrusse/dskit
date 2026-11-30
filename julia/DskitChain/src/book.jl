# The book of a solve (ADR-0334 addendum 1, item 1): the one seam between the scenario values a
# chain draws and the contracts a program sizes. The package names no instrument; a child's book
# type turns a cell x scenario value matrix and the tick's book tables into a profit matrix.

"""A book: one method `profit_matrix(book, values, tick)` per concrete type, and no fallback."""
abstract type ScenarioBook end

"""
    ScenarioValues(cells, values)

The scenario values of one solve: `values[i, s]` is the value of the cell `cells[i]` (a roster
position) in scenario `s`, for the usable cells only.
"""
struct ScenarioValues
    cells::Vector{Int}
    values::Matrix{Float64}
end

"""
    profit_matrix(book, values::ScenarioValues, tick) -> (; contracts, profit, upper)

The contracts of `book` at `tick` with their profit per unit in each scenario (contracts x
scenarios, one column per scenario of `values`) and the most units each may take. A book reads
its own tables from `tick.tables`; the kernel never reads a book-table column itself. No
fallback method: `check_book` refuses a book type without one when the task starts.
"""
function profit_matrix end

"""The book constructors, by name: `constructor(spec)` builds a book from its config object."""
const BOOKS = Registry{Any}("book", "bad_config")

"""
    register_book!(name, constructor)

Register `constructor(spec) -> ScenarioBook` under `name`, the `settings.book.name` a config
gives. A child registers its own books at its init.
"""
register_book!(name::AbstractString, constructor) = register!(BOOKS, name, constructor)

"""
    check_book(book)

`book` after checking that it is a `ScenarioBook` with a `profit_matrix` method; refuses
(`bad_config`) naming its type otherwise.
"""
function check_book(book)
    book isa ScenarioBook || refuse("bad_config", "a book constructor returned $(typeof(book)), not a ScenarioBook")
    hasmethod(profit_matrix, Tuple{typeof(book),ScenarioValues,Tick}) ||
        refuse("bad_config", "the book type $(typeof(book)) has no profit_matrix method")
    return book
end

"""
    book_from(spec)

The book of the config object `spec` ({name, ...}): the constructor registered under its
`name` applied to `spec`, then `check_book`. Refuses (`bad_config`) an object without a name or
a name no book is registered under, naming it.
"""
function book_from(spec)
    (spec isa Dict{String,Any} && get(spec, "name", nothing) isa String) ||
        refuse("bad_config", "settings.book is an object {name, ...}")
    return check_book(lookup(BOOKS, spec["name"])(spec))
end

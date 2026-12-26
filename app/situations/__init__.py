"""
Cross-Functional CEO Decision (VS-04): the deals on which functions want different things.

Support and Sales are VS-01's, asked as VS-01 asks them. Finance joins them. The package states
every position whole, and settles a disagreement by one named rule or says that none settles it.
All it writes is a person's decision, with the situation as that person saw it. It uses no
language model.

    finance     the third Analyst: a contract's last day for notice against a deal's close
    rules       the rulebook: VS-01's conflict rules as they stand, and VS-04's own
    settle      one outcome per disagreement, decided or undecided
    facts       the records a request starts from, read in bulk
    view        what a situation says, its order, and the limitation texts
    service     situations_at, which runs them in order, and decide

The contract is Appendix A of CONTEXT/VS04_IMPLEMENTATION_PLAN.md.
"""

"""
Executive Account 360 (VS-03): everything the platform knows about one customer.

A composition of VS-01 and VS-02. It computes no signal, band, rate or total
of its own: each comes from the frozen function that owns it. It reads one
source system at one date, writes nothing, and calls no model.

    facts            the records of one customer, read once
    contract_terms   the two term sentences of a contract, and the dates
                     that follow from them
    people           one row per person, with every role they hold
    timeline         what happened up to the date, and what is dated after
    view             the canonical account, its hash and its citations
    service          account_view, which runs them in order

The contract is Appendix A of CONTEXT/VS03_IMPLEMENTATION_PLAN.md.
"""

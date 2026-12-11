"""Scenario evals: simulated applicants talk to the real agent, and each conversation is scored.

They call real models, cost money and aren't deterministic, so they live outside ``tests/`` and
run on purpose: ``pnpm eval`` (see ``python -m evals --help``). architecture.md §2c explains what
they decide: the cheapest model that meets the quality bar.
"""

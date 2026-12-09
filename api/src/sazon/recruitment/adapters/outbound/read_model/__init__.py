"""SQL read models: the read side's outbound adapters, one module per read-model port.

They query the tables directly and build views, never aggregates, so they sit apart from
``persistence/`` (the write side's repositories). They read Recruitment's own
tables from ``persistence.tables`` and, for the transcript, Screening's (``screening_tables``).
"""

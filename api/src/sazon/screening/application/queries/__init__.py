"""Query services: the read side, next to ``use_cases/`` (the write side).

Each one is called through an inbound port and reads through an outbound read-model port that
an SQL adapter in ``adapters/outbound/read_model/`` implements.
"""

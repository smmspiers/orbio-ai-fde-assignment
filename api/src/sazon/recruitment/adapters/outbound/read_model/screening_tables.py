"""Screening's tables, as far as Recruitment's read models need them.

Recruitment doesn't import Screening's code (the contexts are independent, and import-linter
checks it), so the one table it reads is declared here as a lightweight ``table()``: the columns
the detail view relies on, and nothing else. If Screening renames them, the detail test fails.
"""

import sqlalchemy as sa

from sazon.platform.db import UtcDateTime

screening_message = sa.table(
    "screening_message",
    sa.column("screening_id", sa.Uuid()),
    sa.column("position", sa.Integer()),
    sa.column("role", sa.String()),
    sa.column("text", sa.String()),
    sa.column("sent_at", UtcDateTime()),
    sa.column("language", sa.String()),
)
APPLICANT_ROLE = "applicant"

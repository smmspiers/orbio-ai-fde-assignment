"""Inbound ports: the Recruitment use cases, as adapters (HTTP, Screening's pipeline) see them.

Each port is implemented by the class of the same name without ``Port`` in ``use_cases/``.
``CreateCandidatePort`` and ``EraseCandidatePort`` are the only things Screening's
``CandidatePipeline`` adapter may call: the one permitted crossing between the contexts.
"""

from typing import Protocol

from sazon.recruitment.application.dto import (
    AddNoteRequest,
    CreateCandidateRequest,
    HireRequest,
    RejectRequest,
    ScheduleInterviewRequest,
    ShortlistRequest,
)
from sazon.shared_kernel.ids import CandidateId


class CreateCandidatePort(Protocol):
    async def execute(self, request: CreateCandidateRequest) -> None: ...


class EraseCandidatePort(Protocol):
    async def execute(self, candidate_id: CandidateId) -> None: ...


class ShortlistCandidatePort(Protocol):
    async def execute(self, request: ShortlistRequest) -> None: ...


class ScheduleInterviewPort(Protocol):
    async def execute(self, request: ScheduleInterviewRequest) -> None: ...


class HireCandidatePort(Protocol):
    async def execute(self, request: HireRequest) -> None: ...


class RejectCandidatePort(Protocol):
    async def execute(self, request: RejectRequest) -> None: ...


class AddRecruiterNotePort(Protocol):
    async def execute(self, request: AddNoteRequest) -> None: ...

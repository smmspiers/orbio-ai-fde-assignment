"""GetPipelineOverview: counts per status for the dashboard's tabs, and cities for its filter."""

from sazon.recruitment.application.ports.outbound import PipelineOverviewReadModel
from sazon.recruitment.application.queries.views import PipelineOverviewView


class GetPipelineOverview:
    def __init__(self, *, overview: PipelineOverviewReadModel) -> None:
        self._overview = overview

    async def execute(self) -> PipelineOverviewView:
        return await self._overview.read()

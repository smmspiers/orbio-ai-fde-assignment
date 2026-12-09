"""Token usage, cost and request counts, recorded by wrapping each agent's model.

Costs come from ``genai-prices`` through PydanticAI (``ModelResponse.cost()``), priced per
request, so tiered rate cards (e.g. Haiku 5.5 above 100K prompt tokens) are applied correctly.
A model it can't price (a local Ollama model, the test model) is counted as unpriced.
"""

from dataclasses import dataclass
from decimal import Decimal

from pydantic_ai.messages import ModelMessage, ModelResponse
from pydantic_ai.models import Model, ModelRequestParameters
from pydantic_ai.models.wrapper import WrapperModel
from pydantic_ai.settings import ModelSettings


@dataclass
class Usage:
    requests: int = 0
    input_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    output_tokens: int = 0
    cost_usd: Decimal = Decimal(0)
    unpriced_requests: int = 0

    def add(self, other: Usage) -> None:
        self.requests += other.requests
        self.input_tokens += other.input_tokens
        self.cache_read_tokens += other.cache_read_tokens
        self.cache_write_tokens += other.cache_write_tokens
        self.output_tokens += other.output_tokens
        self.cost_usd += other.cost_usd
        self.unpriced_requests += other.unpriced_requests


class Meter:
    """Accumulates usage across requests. Conversations run as tasks on one event loop, so
    updates never interleave."""

    def __init__(self) -> None:
        self.usage = Usage()

    def record(self, response: ModelResponse) -> None:
        usage = response.usage
        try:
            cost: Decimal | None = response.cost().total_price
        except LookupError, ValueError:
            cost = None
        self.usage.requests += 1
        self.usage.input_tokens += usage.input_tokens
        self.usage.cache_read_tokens += usage.cache_read_tokens
        self.usage.cache_write_tokens += usage.cache_write_tokens
        self.usage.output_tokens += usage.output_tokens
        if cost is None:
            self.usage.unpriced_requests += 1
        else:
            self.usage.cost_usd += cost


class MeteredModel(WrapperModel):
    def __init__(self, wrapped: Model, meter: Meter) -> None:
        super().__init__(wrapped)
        self.meter = meter

    async def request(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
    ) -> ModelResponse:
        response = await super().request(messages, model_settings, model_request_parameters)
        self.meter.record(response)
        return response

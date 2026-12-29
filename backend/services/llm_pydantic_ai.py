"""Gemini through Pydantic AI agents. Used when WORKFLOW_ENGINE=pydantic_ai.

Pydantic AI runs the conversation: the answer's schema, the tool calls and the history. Every request it makes
still goes through `GuardedCalls`, so the time limits, retries, breaker and status match the other client.
"""

import os

from google import genai
from google.genai import types
from pydantic_ai import Agent, ModelSettings, NativeOutput, RunContext, Tool, UsageLimits
from pydantic_ai.exceptions import AgentRunError, ModelAPIError, ModelHTTPError
from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart
from pydantic_ai.models import ModelRequestParameters
from pydantic_ai.models.google import GoogleModel
from pydantic_ai.models.wrapper import WrapperModel
from pydantic_ai.providers.google import GoogleProvider

from backend.services.llm import (
    SYSTEM,
    Answer,
    GuardedCalls,
    LLMError,
    RunTool,
    ToolSpec,
    api_failure,
    connection_failure,
    prompt,
)
from backend.services.telemetry import LLM_TOKENS

# Otherwise the library prints a banner and asks the internet for a newer version of itself once a day.
os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")
os.environ.setdefault("PYDANTIC_AI_NO_VERSION_CHECK", "1")


class PydanticAIReasoner(GuardedCalls[ModelResponse]):
    def __init__(
        self,
        api_key: str,
        model: str,
        timeout_seconds: float,
        http_options: types.HttpOptions | None = None,
        *,
        attempt_seconds: float = 6.0,
    ) -> None:
        super().__init__(model, timeout_seconds, attempt_seconds)
        self._client = genai.Client(api_key=api_key, http_options=http_options)
        self._gemini = _GuardedModel(GoogleModel(model, provider=GoogleProvider(client=self._client)), self)

    async def answer(self, task: str, evidence: dict, schema: type[Answer]) -> Answer:
        # No second try at the schema: the rules answer instead, as they do for any other bad answer.
        agent = Agent(self._gemini, output_type=NativeOutput(schema), instructions=SYSTEM, retries=0)
        try:
            return (await agent.run(prompt(task, evidence))).output
        except AgentRunError as error:
            raise LLMError("the answer did not match the schema") from error

    async def use_tools(self, task: str, evidence: dict, tools: list[ToolSpec], run: RunTool, *, max_calls: int) -> str:
        """Let the model call read-only tools until it answers in words or uses up its budget."""
        used = 0

        def as_tool(spec: ToolSpec) -> Tool:
            async def call(**arguments) -> dict:
                nonlocal used
                used += 1
                return await run(spec.name, arguments) if used <= max_calls else {"error": "No lookups left."}

            # One at a time, so lookups are counted and listed in the order the model asked for them.
            return Tool.from_schema(call, spec.name, spec.description, spec.arguments.model_json_schema(), sequential=True)

        def settings(ctx: RunContext) -> ModelSettings:
            # With the budget spent, the model may still see the tools but can only answer.
            return ModelSettings(tool_choice="auto" if _asked_for(ctx.messages) < max_calls else "none")

        agent = Agent(
            self._gemini,
            instructions=SYSTEM,
            tools=[as_tool(spec) for spec in tools],
            model_settings=settings,
            # A tool that does not exist uses up a lookup too, and must not end the conversation.
            retries={"tools": max_calls, "output": 0},
        )
        try:
            # Every request but the last must use up a lookup, so more than this means it will not answer.
            return (await agent.run(prompt(task, evidence), usage_limits=UsageLimits(request_limit=max_calls + 1))).output
        except AgentRunError as error:
            raise LLMError("it did not finish with an answer") from error

    async def guarded_request(
        self,
        model: GoogleModel,
        messages: list[ModelMessage],
        settings: ModelSettings | None,
        parameters: ModelRequestParameters,
    ) -> ModelResponse:
        async def send() -> ModelResponse:
            try:
                return await model.request(messages, settings, parameters)
            except ModelHTTPError as error:
                raise api_failure(error.status_code, error.body) from error
            except ModelAPIError as error:
                raise connection_failure(error.__cause__ or error) from error

        response = await self._guard(send)
        LLM_TOKENS.labels("prompt").inc(response.usage.input_tokens)
        LLM_TOKENS.labels("answer").inc(response.usage.output_tokens)
        return response

    async def close(self) -> None:
        await self._client.aio.aclose()


class _GuardedModel(WrapperModel):
    """Sends each of an agent's requests through the reasoner's guard."""

    def __init__(self, wrapped: GoogleModel, reasoner: PydanticAIReasoner) -> None:
        super().__init__(wrapped)
        self._reasoner = reasoner

    async def request(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
    ) -> ModelResponse:
        return await self._reasoner.guarded_request(self.wrapped, messages, model_settings, model_request_parameters)


def _asked_for(messages: list[ModelMessage]) -> int:
    return sum(isinstance(part, ToolCallPart) for m in messages if isinstance(m, ModelResponse) for part in m.parts)

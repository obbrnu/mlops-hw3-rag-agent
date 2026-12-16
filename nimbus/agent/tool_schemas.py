from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from nimbus.agent.errors import ToolError
from nimbus.api.schemas import (
    Account,
    ServiceId,
    ServiceStatus,
    Ticket,
    TicketCreate,
    TicketDraft,
)


class ToolArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class SearchKnowledgeArgs(ToolArgs):
    query: str = Field(min_length=1)


class GetAccountArgs(ToolArgs): pass


class GetServiceStatusArgs(ToolArgs):
    service_id: ServiceId


class GetTicketArgs(ToolArgs):
    ticket_id: str = Field(pattern=r"^[A-Za-z0-9_-]+$")


class ChunkInfo(BaseModel):
    document_id: str
    version: int
    chunk_id: int
    score: float


class KnowledgeSource(ChunkInfo):
    title: str
    chunk_text: str
    source_kind: Literal["manual"]


class FilteredSource(ChunkInfo):
    source_kind: str
    reason: str


class SearchKnowledgeResult(BaseModel):
    sources: list[KnowledgeSource]
    filtered: list[FilteredSource] = Field(exclude=True)


TOOL_ARGS = {
    "search_knowledge": SearchKnowledgeArgs,
    "get_account": GetAccountArgs,
    "get_service_status": GetServiceStatusArgs,
    "get_ticket": GetTicketArgs,
    "prepare_ticket": TicketDraft,
}

TOOL_RESULTS = {
    "search_knowledge": SearchKnowledgeResult,
    "get_account": Account,
    "get_service_status": ServiceStatus,
    "get_ticket": Ticket,
    "prepare_ticket": TicketCreate,
}

TOOL_DESCRIPTIONS = {
    "search_knowledge": (
        "Поиск по документации NimbusDesk. Используй для получения правил, ограничений тарифов и инструкций по использованию сервиса."
    ),
    "get_account": (
        "Получение текущего тарифа, региона, занятого места и квоты хранилища организации пользователя."
    ),
    "get_service_status": (
        "Получение текущего состояния сервиса и информации об инцидентах. upload - загрузка файлов, auth - авторизация, search - поиск."
    ),
    "get_ticket": (
        "Получение информации и текущего статуса обращения пользователя по его идентификатору."
    ),
    "prepare_ticket": (
        "Подготовка черновика обращения в поддержку по просьбе пользователя. Для отправки требуется отдельное подтверждение."
    ),
}

LLM_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": TOOL_ARGS[name].model_json_schema(),
        },
    } for name, description in TOOL_DESCRIPTIONS.items()
]


def _validate(schemas: dict, name: str, data: dict, error_code: str):
    if not isinstance(name, str) or name not in schemas:
        raise ToolError("unknown_tool")

    try:
        return schemas[name].model_validate(data)
    except ValidationError as error:
        raise ToolError(error_code) from error


def validate_tool_args(name: str, arguments: dict) -> ToolArgs | TicketDraft:
    return _validate(TOOL_ARGS, name, arguments, "invalid_tool_arguments")


def validate_tool_result(name: str, result: dict) -> BaseModel:
    return _validate(TOOL_RESULTS, name, result, "invalid_tool_result")
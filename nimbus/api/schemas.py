from pydantic import BaseModel
from typing import Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field


ServiceId = Literal["upload", "auth", "search"]


class Account(BaseModel):
    tenant_id: str
    name: str
    plan: str
    region: str
    storage_used_gib: int
    storage_limit_gib: int


class ServiceStatus(BaseModel):
    service_id: ServiceId
    region: str
    status: str
    incident_id: str | None
    description: str


class Ticket(BaseModel):
    ticket_id: str
    service_id: ServiceId
    subject: str
    description: str
    priority: str
    status: str


class TicketDraft(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    service_id: ServiceId
    subject: str = Field(min_length=1)
    description: str = Field(min_length=1)
    priority: Literal["P1", "P2", "P3"]


class TicketCreate(TicketDraft):
    proposal_id: UUID
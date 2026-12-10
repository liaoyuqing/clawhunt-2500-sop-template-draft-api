from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, field_validator

# ---------------------------------------------------------------------------
# due_rule: discriminated union, extra keys rejected
# ---------------------------------------------------------------------------


class DueRuleRelative(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["relative"]
    offset_minutes: int = Field(ge=0, le=525600)


class DueRuleAbsolute(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["absolute"]
    at: datetime

    @field_validator("at")
    @classmethod
    def _aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("absolute due_rule.at must carry a timezone offset")
        return value


class DueRuleAfterStep(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["after_step"]
    step_id: uuid.UUID
    offset_minutes: int = Field(ge=0, le=525600)


DueRule = Annotated[
    Union[DueRuleRelative, DueRuleAbsolute, DueRuleAfterStep],
    Field(discriminator="type"),
]


# ---------------------------------------------------------------------------
# condition: recursive discriminated union
# ---------------------------------------------------------------------------


class ConditionAlways(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["always"]


class ConditionFieldEquals(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["field_equals"]
    field: str = Field(min_length=1, max_length=80)
    value: Union[str, int, float, bool]


class ConditionFieldIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["field_in"]
    field: str = Field(min_length=1, max_length=80)
    values: list[Union[str, int]] = Field(min_length=1, max_length=50)


class ConditionAll(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["all"]
    conditions: list["Condition"] = Field(min_length=1, max_length=20)


class ConditionAny(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["any"]
    conditions: list["Condition"] = Field(min_length=1, max_length=20)


class ConditionNot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["not"]
    condition: "Condition"


Condition = Annotated[
    Union[
        ConditionAlways,
        ConditionFieldEquals,
        ConditionFieldIn,
        ConditionAll,
        ConditionAny,
        ConditionNot,
    ],
    Field(discriminator="kind"),
]

ConditionAll.model_rebuild()
ConditionAny.model_rebuild()
ConditionNot.model_rebuild()


# ---------------------------------------------------------------------------
# request / response payloads
# ---------------------------------------------------------------------------


class StepIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID | None = None
    name: str = Field(min_length=1, max_length=200)
    exec_role: str = Field(min_length=1, max_length=64)
    due_rule: DueRule
    condition: Condition = Field(default_factory=lambda: ConditionAlways(kind="always"))
    depends_on: list[uuid.UUID] = Field(default_factory=list, max_length=100)
    is_required: bool = True


class TemplateCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    stage: str = Field(max_length=120)
    owner_role: str = Field(min_length=1, max_length=64)
    site_id: str | None = Field(default=None, max_length=64)
    description: str | None = Field(default=None, max_length=2000)
    steps: list[StepIn] = Field(default_factory=list, max_length=200)


class TemplatePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=200)
    stage: str | None = Field(default=None, max_length=120)
    owner_role: str | None = Field(default=None, min_length=1, max_length=64)
    description: str | None = Field(default=None, max_length=2000)
    steps: list[StepIn] | None = Field(default=None, max_length=200)


class StepPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=200)
    exec_role: str | None = Field(default=None, min_length=1, max_length=64)
    due_rule: DueRule | None = None
    condition: Condition | None = None
    depends_on: list[uuid.UUID] | None = Field(default=None, max_length=100)
    is_required: bool | None = None


class ReorderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    step_ids: list[uuid.UUID] = Field(min_length=1, max_length=200)


class StepOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    seq: int
    name: str
    exec_role: str
    due_rule: dict
    condition: dict
    depends_on: list[uuid.UUID]
    is_required: bool


class TemplateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    org_id: str
    site_id: str
    name: str
    stage: str
    status: str
    owner_role: str
    version: int
    description: str | None
    source_template_id: uuid.UUID | None
    published_at: datetime | None
    created_at: datetime
    updated_at: datetime


class TemplateDetail(TemplateOut):
    steps: list[StepOut]


class TemplatePage(BaseModel):
    items: list[TemplateOut]
    total: int
    page: int
    page_size: int


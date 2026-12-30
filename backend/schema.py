from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Edit(StrictModel):
    operation: Literal["add", "revise", "remove"]
    item_id: str | None
    kind: Literal["sensory_target", "ingredient", "technique", "constraint", "decision", "open_question"]
    text: str
    intent: Literal["chef_directive", "tentative", "ai_suggestion", "reference"]
    evidence_quote: str
    reason: str


class Plan(StrictModel):
    title: str | None
    summary: str = Field(max_length=10000)
    reply: str
    edits: list[Edit] = Field(max_length=24)
    recall_query: str | None


class Turn(StrictModel):
    session_id: str = Field(min_length=1, max_length=120)
    request_id: str = Field(min_length=8, max_length=120)
    text: str = Field(max_length=5000)
    images: list[str] = Field(default_factory=list, max_length=4)
    web_search: bool = False


class Action(StrictModel):
    type: Literal["create_session", "save_dish", "accept_reference", "dismiss_reference", "remove_reference",
                  "edit_claim", "review_claim", "retry_job", "seed_demo", "curate_trace", "attach_dish",
                  "record_cook", "set_stage", "run_demo_eval", "rate_trace"]
    session_id: str | None = None
    request_id: str = Field(min_length=8, max_length=120)
    expected_revision: int | None = None
    title: str | None = Field(default=None, max_length=160)
    target_id: str | None = Field(default=None, max_length=120)
    text: str | None = Field(default=None, max_length=2000)
    rating: Literal['up','down'] | None = None
    comment: str = Field(default='',max_length=4000)
    feedback_revision: int = Field(default=0,ge=0)


class Reply(StrictModel):
    text: str


class Match(StrictModel):
    candidate_id: str | None
    recap: str


def validate_images(images):
    import re
    if any(len(i) > 5_500_000 or not re.fullmatch(r"data:image/(jpeg|png|webp);base64,[A-Za-z0-9+/=]+", i) for i in images):
        raise ValueError("照片請使用 JPG、PNG 或 WebP，每張小於 4 MB。")

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class Analysis(BaseModel):
    is_question: bool = False
    question: str = ""
    task: str = ""
    instructions: list[str] = Field(default_factory=list)
    input_data: str = ""
    constraints: list[str] = Field(default_factory=list)
    output_format: str = ""
    task_types: list[str] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    confidence: float = 0.0


class Solution(BaseModel):
    method: str = ""
    work: str = ""
    final_answer: str = ""
    explanation: str = ""
    assumptions: list[str] = Field(default_factory=list)
    code: str = ""


class Verification(BaseModel):
    passed: bool = False
    summary: str = ""
    issues: list[str] = Field(default_factory=list)
    checks_performed: list[str] = Field(default_factory=list)


class ProcessedMessage(BaseModel):
    telegram_message_id: int
    chat_id: int
    sender_id: int | None = None
    sender_name: str | None = None
    original_text: str
    analysis_json: str = "{}"
    solution_json: str = "{}"
    verification_json: str = "{}"
    status: Literal["pending", "processing", "answered", "needs_info", "failed", "ignored"]
    error: str | None = None
    reply_to_message_id: int | None = None
    created_at: datetime | None = None

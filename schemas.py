"""Offline configuration, strict data contracts and privacy screening."""
import os, json, re
from typing import Literal
from pydantic import BaseModel, ConfigDict, field_validator, model_validator

MODE = "offline_simulation"
MAX_CYCLES = 4
MAX_ATTEMPTS = 12
MAX_PER_OPERATION = 2
MAX_PROMPT_CHARS = 8000
MAX_SCHEMA_CHARS = 20000
MAX_COMBINED_CHARS = 28000
MAX_OUTPUT_TOKENS = 3072
FUTURE_HTTP_TIMEOUT_MS = 30000  # documentation only; no transport

def require_offline():
    if MODE != "offline_simulation" or os.getenv("GEMINI_API_KEY"):
        raise RuntimeError("Offline mode requires an absent credential.")

require_offline()

class StrictContract(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)

    @field_validator("*")
    @classmethod
    def reject_blank_text(cls, value):
        if isinstance(value, str) and not value.strip():
            raise ValueError("Blank text")
        if isinstance(value, list) and any(isinstance(x, str) and not x.strip() for x in value):
            raise ValueError("Blank list entry")
        return value

class Requirement(StrictContract):
    requirement_id: str
    requirement_text: str
    category: Literal["required", "preferred", "unknown"]
    requirement_type: Literal["skill", "experience", "education", "credential", "other"]
    source_excerpt: str

class FactEvidence(StrictContract):
    field_name: str
    source_excerpt: str

class Ambiguity(StrictContract):
    ambiguity_id: str
    field_name: str
    description: str
    source_excerpts: list[str]
    material: bool
    status: Literal["open", "resolved", "unresolved"]

class ExtractedRequirements(StrictContract):
    employer: str | None
    job_title: str | None
    employment_type: str | None
    work_model: Literal["remote", "hybrid", "onsite", "unknown", "conflicting"]
    location: str | None
    salary_min_usd: int | None
    salary_max_usd: int | None
    minimum_experience_years: float | None
    requirements: list[Requirement]
    application_constraints: list[str]
    fact_evidence: list[FactEvidence]
    missing_fields: list[str]
    ambiguities: list[Ambiguity]

    @model_validator(mode="after")
    def check_numbers(self):
        lo, hi = self.salary_min_usd, self.salary_max_usd
        if any(x is not None and x < 0 for x in (lo, hi, self.minimum_experience_years)):
            raise ValueError("Negative normalized value")
        if lo is not None and hi is not None and lo > hi:
            raise ValueError("Reversed salary range")
        return self

class RequirementMatch(StrictContract):
    requirement_id: str
    classification: Literal["direct", "transferable", "gap"]
    evidence_ids: list[str]
    rationale: str
    transferable_note: str | None

class RequirementMatches(StrictContract):
    matches: list[RequirementMatch]
    ambiguities: list[Ambiguity]

class Decision(StrictContract):
    action: Literal["ask_user", "compare_source", "finish"]
    target_ambiguity_id: str | None
    question: str | None
    comparison_focus: str | None
    reason: str

    @model_validator(mode="after")
    def check_arguments(self):
        target, q, focus = self.target_ambiguity_id, self.question, self.comparison_focus
        valid = ((self.action == "finish" and target is q is focus is None)
                 or (self.action == "ask_user" and target and q and focus is None)
                 or (self.action == "compare_source" and target and focus and q is None))
        if not valid:
            raise ValueError("Invalid action arguments")
        return self

EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE = re.compile(r"(?<!\d)(?:\+?1[\s.-]?)?(?:\(\d{3}\)|\d{3})[\s.-]?\d{3}[\s.-]?\d{4}(?!\d)")
class SafetyBlocked(ValueError):
    pass

def screen_text_for_pii(text):
    if not isinstance(text, str) or EMAIL.search(text) or PHONE.search(text):
        raise SafetyBlocked("Privacy restriction")
    return True

def screen_bounded_data(value, limit=MAX_PROMPT_CHARS):
    serialized = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, allow_nan=False)
    if len(serialized) > limit:
        raise SafetyBlocked("Length restriction")
    screen_text_for_pii(serialized)
    def visit(item):
        if isinstance(item, str):
            screen_text_for_pii(item)
        elif isinstance(item, dict):
            for key, content in item.items():
                visit(key); visit(content)
        elif isinstance(item, (list, tuple)):
            for content in item: visit(content)
    visit(value)
    return True

def normalize_text(text):
    return " ".join(text.lower().split()).rstrip(".")

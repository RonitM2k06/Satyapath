"""Dataclasses shared across Satyapath: Case, EvidenceFile, Finding, ModuleResult, FileResult, Review."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

BBox = tuple[int, int, int, int]  # x, y, w, h


@dataclass
class Case:
    case_id: Optional[int] = None
    title: str = ""
    officer_name: str = ""
    created_at: Optional[str] = None


@dataclass
class EvidenceFile:
    file_id: Optional[int] = None
    case_id: int = 0
    original_name: str = ""
    sha256: str = ""
    working_path: str = ""
    mime: str = ""
    pages: int = 1
    ingested_at: Optional[str] = None


@dataclass
class Finding:
    file_id: int
    module: str            # "A" | "B" | "C" | "D"
    type: str
    score: float           # 0-1
    reason: str = ""
    page: int = 0
    bbox: Optional[BBox] = None   # x, y, w, h
    evidence_ref: str = ""
    finding_id: Optional[int] = None

    def __post_init__(self):
        if not 0.0 <= self.score <= 1.0:
            raise ValueError(f"score must be in [0, 1], got {self.score}")


@dataclass
class ModuleResult:
    module: str            # "A" | "B" | "C" | "D"
    score: float = 0.0     # 0-1
    findings: list[Finding] = field(default_factory=list)


@dataclass
class FileResult:
    file_id: int
    score: float = 0.0     # 0-100
    verdict: str = ""
    confidence: str = ""   # high | medium | low
    module_scores: dict[str, float] = field(default_factory=dict)
    findings: list[Finding] = field(default_factory=list)


@dataclass
class Review:
    finding_id: int
    officer: str
    decision: str          # accept | reject | correct
    note: str = ""
    review_id: Optional[int] = None
    timestamp: Optional[str] = None

    def __post_init__(self):
        if self.decision not in ("accept", "reject", "correct"):
            raise ValueError(f"invalid decision: {self.decision}")

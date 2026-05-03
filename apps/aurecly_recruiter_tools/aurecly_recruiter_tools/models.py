from __future__ import annotations

from dataclasses import dataclass
from typing import List


@dataclass(frozen=True)
class VacancyProfile:
    title: str
    stack: str

    @classmethod
    def default_hft_go(cls) -> "VacancyProfile":
        return cls(
            title="Go Backend Developer - High-Frequency Crypto Trading",
            stack=(
                "Go 1.24+, Linux, low-latency services, exchange connectivity, "
                "WebSocket/FIX-style feeds, order books, PostgreSQL, Redis, "
                "Kafka/Redpanda, Prometheus/OpenTelemetry, Docker/Kubernetes, "
                "pprof, race detector, benchmarking, trading risk controls."
            ),
        )


@dataclass(frozen=True)
class CandidateProfile:
    name: str
    email: str
    cv_text: str


@dataclass(frozen=True)
class ScreeningResult:
    decision: str
    score: int
    positive_signals: List[str]
    missing_signals: List[str]
    rejection_reason: str


@dataclass(frozen=True)
class ScreeningQuestion:
    source: str
    question: str


@dataclass(frozen=True)
class Assignment:
    slug: str
    title: str
    summary: str

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List


@dataclass(frozen=True)
class VacancyProfile:
    title: str
    stack: str
    must_have_keywords: List[str]
    strong_keywords: List[str]
    weak_keywords: List[str]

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
            must_have_keywords=["go", "backend", "linux"],
            strong_keywords=[
                "low latency",
                "crypto",
                "exchange",
                "order book",
                "market data",
                "websocket",
                "kafka",
                "redpanda",
                "redis",
                "postgresql",
                "pprof",
                "race detector",
                "prometheus",
                "opentelemetry",
                "benchmark",
                "trading",
            ],
            weak_keywords=["wordpress", "manual qa", "selenium", "java enterprise"],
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


def _contains(text: str, keyword: str) -> bool:
    text_lower = text.lower()
    keyword_lower = keyword.lower()
    pattern = re.compile(rf"\b{re.escape(keyword_lower)}\b")

    for match in pattern.finditer(text_lower):
        prefix = text_lower[max(0, match.start() - 48) : match.start()]
        clause_prefix = text_lower[max(text_lower.rfind(".", 0, match.start()), text_lower.rfind("\n", 0, match.start())) + 1 : match.start()]
        if re.search(r"\b(no|not|without)\b", clause_prefix) and not re.search(r"\b(but|however)\b", clause_prefix):
            continue
        if re.search(r"\b(no|not|without)\s+(production\s+|direct\s+|real\s+)?(\w+\s+){0,2}$", prefix):
            continue
        if re.search(r"\b(limited|little)\s+(direct\s+)?(\w+\s+){0,2}$", prefix):
            continue
        return True

    return False


def screen_cv(candidate: CandidateProfile, vacancy: VacancyProfile) -> ScreeningResult:
    text = candidate.cv_text.lower()
    positives: List[str] = []
    missing: List[str] = []
    score = 20

    for keyword in vacancy.must_have_keywords:
        if _contains(text, keyword):
            positives.append(keyword)
            score += 12
        else:
            missing.append(keyword)
            score -= 8

    for keyword in vacancy.strong_keywords:
        if _contains(text, keyword):
            positives.append(keyword)
            score += 5

    for keyword in vacancy.weak_keywords:
        if _contains(text, keyword):
            score -= 8

    score = max(0, min(100, score))
    decision = "advance" if score >= 55 and "go" in positives else "reject"
    rejection_reason = ""
    if decision == "reject":
        rejection_reason = "CV does not show enough Go backend and trading/low-latency relevance for this vacancy."

    return ScreeningResult(
        decision=decision,
        score=score,
        positive_signals=positives,
        missing_signals=missing,
        rejection_reason=rejection_reason,
    )


def build_screening_questions(candidate: CandidateProfile, vacancy: VacancyProfile) -> List[ScreeningQuestion]:
    text = candidate.cv_text.lower()
    questions = [
        ScreeningQuestion("vacancy", "Describe how you would keep a Go market-data service low-latency under bursty exchange traffic."),
        ScreeningQuestion("vacancy", "How would you detect and recover from gaps in a WebSocket order-book feed?"),
        ScreeningQuestion("vacancy", "Which metrics and traces would you expose for an order-routing service, and why?"),
    ]

    if "kafka" in text or "redpanda" in text:
        questions.append(ScreeningQuestion("cv", "Your CV mentions Kafka/Redpanda. What delivery guarantees did your services actually rely on?"))
    else:
        questions.append(ScreeningQuestion("cv", "Tell us about the highest-throughput backend component you personally owned."))

    if "pprof" in text or "benchmark" in text:
        questions.append(ScreeningQuestion("cv", "Give an example of a Go performance issue you diagnosed with pprof or benchmarks."))
    else:
        questions.append(ScreeningQuestion("cv", "How do you usually profile and benchmark Go code before optimizing it?"))

    if "postgres" in text or "postgresql" in text:
        questions.append(ScreeningQuestion("cv", "What PostgreSQL bottleneck did you debug in production, and what changed after the fix?"))
    else:
        questions.append(ScreeningQuestion("vacancy", "Where would you draw the boundary between Redis, PostgreSQL, and Kafka in this trading stack?"))

    return questions[:6]


def choose_assignment(candidate: CandidateProfile, vacancy: VacancyProfile) -> Assignment:
    text = candidate.cv_text.lower()
    if "order book" in text or "market data" in text or "websocket" in text:
        return Assignment(
            slug="orderbook-best-bid-ask",
            title="Order Book Best Bid/Ask Aggregator",
            summary="Implement a Go CLI that reads CSV book updates and prints the best bid/ask after each update.",
        )
    return Assignment(
        slug="cross-exchange-spread",
        title="Cross-Exchange Spread Detector",
        summary="Implement a Go CLI that reads JSON ticks and reports spreads above a configured threshold.",
    )

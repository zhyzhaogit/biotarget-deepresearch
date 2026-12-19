"""Translate approved research questions into bounded, source-specific search requests."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from biotarget.schemas import ResearchPlan

SearchSource = Literal["pubmed", "clinicaltrials"]

_STOP_WORDS = frozenset(
    "a an and are as at be by can could did do does for from how in is it may of on or should that the "
    "their this to was were what when where which who will with would about against current currently "
    "drives drive known latest listed new available studies study trials trial clinical evidence "
    "whether findings not drug drugs mechanism mechanisms treatment therapy describe described reported "
    "investigate investigated identify identified evaluate evaluated exist".split()
)
_TOPIC_TERMS = (
    (re.compile(r"耐药|\bresistan", re.IGNORECASE), "resistance"),
    (re.compile(r"招募|入组|\brecruit", re.IGNORECASE), "recruiting"),
    (re.compile(r"安全性|不良反应|\bsafety|\btoxicit", re.IGNORECASE), "safety"),
    (re.compile(r"生物标志物|\bbiomarker", re.IGNORECASE), "biomarker"),
    (re.compile(r"疗效|\befficacy", re.IGNORECASE), "efficacy"),
)


@dataclass(frozen=True)
class SearchQuery:
    question: str
    query: str
    condition: str = ""
    fallback: str = ""


def _words(text: str) -> list[str]:
    return re.findall(r"[^\W_]+(?:[.-][^\W_]+)*", text[:160])


def _phrases(values: list[str], limit: int) -> list[str]:
    unique: dict[str, str] = {}
    for value in values:
        words = [word for word in _words(value) if word.casefold() not in {"and", "or", "not"}]
        phrase = " ".join(words)
        if phrase:
            unique.setdefault(phrase.casefold(), phrase)
        if len(unique) == limit:
            break
    return list(unique.values())


def _alternatives(phrases: list[str]) -> str:
    if len(phrases) < 2:
        return next(iter(phrases), "")
    return "(" + " OR ".join(f"({phrase})" if " " in phrase else phrase for phrase in phrases) + ")"


def build_search_queries(symbol: str, plan: ResearchPlan, source: SearchSource) -> list[SearchQuery]:
    """Compile a primary request and optional broader request for each approved question."""
    target = " ".join(_words(symbol))
    indications = _phrases(plan.focus_indications, 4)
    condition = _alternatives(indications)
    anchor = " AND ".join(part for part in (target, condition if source == "pubmed" else "") if part)
    supplied_focus = _phrases(plan.search_terms, 6) + _phrases(plan.modalities, 5)
    excluded = {word.casefold() for value in [target, *indications] for word in _words(value)}
    focus = _alternatives([
        phrase for phrase in dict.fromkeys(supplied_focus) if any(word.casefold() not in excluded for word in _words(phrase))
    ])
    questions: dict[str, str] = {}
    for question in plan.research_questions:
        value = question.strip()[:300]
        if value:
            questions.setdefault(value.casefold(), value)
        if len(questions) == 5:
            break

    requests = []
    for question in questions.values() or [""]:
        recognized = [term for pattern, term in _TOPIC_TERMS if pattern.search(question)]
        keywords = [
            word for word in _words(question)
            if word.casefold() not in _STOP_WORDS | excluded
            and not any(pattern.search(word) for pattern, _ in _TOPIC_TERMS)
        ]
        topic_words = list(dict.fromkeys([*recognized, *keywords]))[:3]
        topic = " AND ".join(topic_words)
        primary = " AND ".join(part for part in (anchor, topic, focus) if part)
        if not question and not focus:
            primary = f"{target} {condition or 'cancer targeted therapy'}" if source == "pubmed" else target
        fallback_topic = topic if focus else " AND ".join(topic_words[:1])
        broader = " AND ".join(part for part in (anchor, fallback_topic) if part)
        if not (question or focus) or broader == primary:
            broader = ""
        requests.append(SearchQuery(question, primary, condition if source == "clinicaltrials" else "", broader))
    return requests

"""``KnowledgeBase`` backed by ``data/faq.yaml``: approved answers, matched by keyword.

The extractor hands over the applicant's question in their own words. Each entry's keywords are
looked for in it (ignoring case and accents, with typos forgiven for longer words), and the entry
with the most hits wins. No hit means no approved answer, so the agent passes the question on.
Keyword matching is enough for a dozen topics; a larger FAQ would move to embeddings (RAG)
behind the same port.
"""

from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict

from sazon.screening.adapters.outbound.text_matching import closest, fold


class FaqEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    topic: str
    keywords: list[str]
    answer: str


class FaqConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    entries: list[FaqEntry]


class YamlKnowledgeBase:
    def __init__(self, config: FaqConfig) -> None:
        self._entries = [
            (entry, [fold(keyword) for keyword in entry.keywords]) for entry in config.entries
        ]

    @classmethod
    def from_file(cls, path: Path) -> YamlKnowledgeBase:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        return cls(FaqConfig.model_validate(raw))

    def answer(self, question: str) -> str | None:
        folded = fold(question)
        words = folded.split()
        scored = [
            (sum(_mentions(folded, words, keyword) for keyword in keywords), index)
            for index, (_, keywords) in enumerate(self._entries)
        ]
        hits, best = max(scored, default=(0, -1))
        return self._entries[best][0].answer if hits else None


def _mentions(question: str, words: list[str], keyword: str) -> bool:
    if " " in keyword:  # a phrase: must appear as written
        return f" {keyword} " in f" {question} "
    return keyword in words or closest(keyword, words) is not None

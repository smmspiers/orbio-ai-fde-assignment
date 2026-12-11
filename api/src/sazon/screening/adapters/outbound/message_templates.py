"""``MessageTemplates`` backed by ``data/message_templates.yaml``: approved wording, sent as-is.

Every template must exist in every language, and nudges must be numbered 1, 2, …; that is checked
when the file is loaded, so a gap fails at startup rather than mid-conversation.
"""

from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, model_validator

from sazon.shared_kernel.language import Language

type InEveryLanguage = dict[Language, str]


class TemplatesConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    greeting: InEveryLanguage
    nudges: dict[int, InEveryLanguage]
    agent_unavailable: InEveryLanguage
    erasure_check: InEveryLanguage
    erased: InEveryLanguage

    @model_validator(mode="after")
    def _complete(self) -> TemplatesConfig:
        texts = [
            self.greeting,
            self.agent_unavailable,
            self.erasure_check,
            self.erased,
            *self.nudges.values(),
        ]
        if any(set(text) != set(Language) for text in texts):
            msg = f"every template needs all of: {', '.join(Language)}"
            raise ValueError(msg)
        if sorted(self.nudges) != list(range(1, len(self.nudges) + 1)):
            msg = "nudges must be numbered 1, 2, …"
            raise ValueError(msg)
        return self


class YamlMessageTemplates:
    def __init__(self, config: TemplatesConfig, *, privacy_url: str) -> None:
        self._config = config
        self._privacy_url = privacy_url

    @classmethod
    def from_file(cls, path: Path, *, privacy_url: str) -> YamlMessageTemplates:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        return cls(TemplatesConfig.model_validate(raw), privacy_url=privacy_url)

    def greeting(self, language: Language) -> str:
        return self._config.greeting[language].format(privacy_url=self._privacy_url)

    def nudge(self, number: int, language: Language) -> str:
        """The policy decides how many nudges to send; asking for one we don't have is a bug."""
        return self._config.nudges[number][language]

    def agent_unavailable(self, language: Language) -> str:
        return self._config.agent_unavailable[language]

    def erasure_check(self, language: Language) -> str:
        return self._config.erasure_check[language]

    def erased(self, language: Language) -> str:
        return self._config.erased[language]

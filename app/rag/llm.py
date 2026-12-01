"""Клиент генерации: OpenAI-совместимый ChatOpenAI за узким интерфейсом.

Контракт — `docs/research/05-rag-answering.md` FR-6, FR-12. Пайплайн зависит от
`LLMClient`, поэтому тесты подменяют генератор без сети: `openai` 3.x ходит
через собственный `httpx2`, который `respx` не перехватывает.
"""

from collections.abc import AsyncIterator
from typing import Any, Protocol

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from app.core.config import Settings, get_settings


class LLMError(Exception):
    """LLM недоступна или вернула ошибку провайдера."""


class LLMClient(Protocol):
    """Минимальный контракт генерации для пайплайна ответа."""

    model_name: str

    async def complete(
        self, *, system: str, user: str, temperature: float | None = None
    ) -> str: ...

    def stream(
        self, *, system: str, user: str, temperature: float | None = None
    ) -> AsyncIterator[str]: ...


def message_text(content: Any) -> str:
    """Текст ответа модели независимо от формата блоков LangChain."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type") == "text":
                parts.append(str(block.get("text", "")))
        return "".join(parts)
    return str(content)


class LangChainLLM:
    """Генерация через `ChatOpenAI` с параметрами из окружения."""

    def __init__(self, settings: Settings | None = None, model: Any | None = None) -> None:
        settings = settings or get_settings()
        self.model_name = settings.LLM_MODEL
        self._model = model or ChatOpenAI(
            model=settings.LLM_MODEL,
            base_url=settings.LLM_BASE_URL,
            api_key=settings.LLM_API_KEY,
            temperature=settings.LLM_TEMPERATURE,
            top_p=settings.LLM_TOP_P,
            max_tokens=settings.LLM_MAX_TOKENS,
            timeout=settings.LLM_REQUEST_TIMEOUT_SECONDS,
        )

    async def complete(
        self, *, system: str, user: str, temperature: float | None = None
    ) -> str:
        """Один вызов генерации; ошибки провайдера превращаются в `LLMError`."""
        model = self._model
        if temperature is not None:
            model = model.bind(temperature=temperature)
        try:
            result = await model.ainvoke(
                [SystemMessage(content=system), HumanMessage(content=user)]
            )
        except Exception as exc:  # noqa: BLE001 — недоступность любой природы
            raise LLMError("LLM недоступна") from exc
        return message_text(result.content).strip()

    async def stream(
        self, *, system: str, user: str, temperature: float | None = None
    ) -> AsyncIterator[str]:
        """Потоковая генерация: фрагменты текста по мере прихода от модели."""
        model = self._model
        if temperature is not None:
            model = model.bind(temperature=temperature)
        try:
            async for chunk in model.astream(
                [SystemMessage(content=system), HumanMessage(content=user)]
            ):
                text = message_text(chunk.content)
                if text:
                    yield text
        except Exception as exc:  # noqa: BLE001 — недоступность любой природы
            raise LLMError("LLM недоступна") from exc

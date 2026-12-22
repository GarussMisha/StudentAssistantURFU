"""Клиент генерации: OpenAI-совместимый ChatOpenAI/AsyncOpenAI за узким интерфейсом.

Контракт — `docs/research/05-rag-answering.md` FR-6, FR-12. Пайплайн зависит от
`LLMClient`, поэтому тесты подменяют генератор без сети: `openai` 3.x ходит
через собственный `httpx2`, который `respx` не перехватывает.

Стриминг идёт через `openai` SDK, а не через `ChatOpenAI.astream`: сервер отдаёт
размышления в нестандартном поле дельты `reasoning_content`, а `langchain-openai`
1.7.2 такие поля отбрасывает (проверено пробой 2026-12-22). `complete()` остаётся
на LangChain — там размышлений нет.
"""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any, Protocol

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from openai import AsyncOpenAI

from app.core.config import Settings, get_settings


class LLMError(Exception):
    """LLM недоступна или вернула ошибку провайдера."""


@dataclass(frozen=True)
class LLMPiece:
    """Фрагмент ответа модели: текст ответа и/или размышления (reasoning-токены)."""

    text: str = ""
    reasoning: str = ""


class LLMClient(Protocol):
    """Минимальный контракт генерации для пайплайна ответа."""

    model_name: str

    async def complete(
        self, *, system: str, user: str, temperature: float | None = None
    ) -> str: ...

    def stream(
        self, *, system: str, user: str, temperature: float | None = None
    ) -> AsyncIterator[LLMPiece]: ...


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
    """Генерация через `ChatOpenAI`/`AsyncOpenAI` с параметрами из окружения."""

    def __init__(
        self,
        settings: Settings | None = None,
        model: Any | None = None,
        stream_client: Any | None = None,
    ) -> None:
        settings = settings or get_settings()
        self.model_name = settings.LLM_MODEL
        self._temperature = settings.LLM_TEMPERATURE
        self._top_p = settings.LLM_TOP_P
        self._max_tokens = settings.LLM_MAX_TOKENS
        self._timeout = settings.LLM_REQUEST_TIMEOUT_SECONDS
        self._model = model or ChatOpenAI(
            model=settings.LLM_MODEL,
            base_url=settings.LLM_BASE_URL,
            api_key=settings.LLM_API_KEY,
            temperature=settings.LLM_TEMPERATURE,
            top_p=settings.LLM_TOP_P,
            max_tokens=settings.LLM_MAX_TOKENS,
            timeout=settings.LLM_REQUEST_TIMEOUT_SECONDS,
        )
        # Стриминг — SDK `openai`: сохраняет нестандартные поля дельты
        # (`reasoning_content`), которые отбрасывает `langchain-openai`.
        self._stream_client = stream_client or AsyncOpenAI(
            base_url=settings.LLM_BASE_URL,
            api_key=settings.LLM_API_KEY,
        )

    async def complete(self, *, system: str, user: str, temperature: float | None = None) -> str:
        """Один вызов генерации; ошибки провайдера превращаются в `LLMError`."""
        model = self._model
        if temperature is not None:
            model = model.bind(temperature=temperature)
        try:
            result = await model.ainvoke(
                [SystemMessage(content=system), HumanMessage(content=user)]
            )
        except Exception as exc:  # недоступность любой природы
            raise LLMError("LLM недоступна") from exc
        return message_text(result.content).strip()

    async def stream(
        self, *, system: str, user: str, temperature: float | None = None
    ) -> AsyncIterator[LLMPiece]:
        """Потоковая генерация: фрагменты размышлений и текста по мере прихода."""
        params: dict[str, Any] = {
            "model": self.model_name,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": self._temperature if temperature is None else temperature,
            "top_p": self._top_p,
            "max_tokens": self._max_tokens,
            "timeout": self._timeout,
            "stream": True,
        }
        try:
            stream = await self._stream_client.chat.completions.create(**params)
            async with stream:
                async for chunk in stream:
                    if not chunk.choices:
                        continue
                    delta = chunk.choices[0].delta
                    reasoning = str(getattr(delta, "reasoning_content", "") or "")
                    text = delta.content or ""
                    if text or reasoning:
                        yield LLMPiece(text=text, reasoning=reasoning)
        except Exception as exc:  # недоступность любой природы
            raise LLMError("LLM недоступна") from exc

    async def aclose(self) -> None:
        """Закрыть клиент стриминга (пул соединений httpx) при остановке."""
        await self._stream_client.close()

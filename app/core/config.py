"""Конфигурация приложения — единственный источник настроек из окружения.

Полный перечень переменных и значений по умолчанию — `.env.example`;
исторический справочник — docs/research/03-cross-cutting-contracts.md §5.4.
Значения не хардкодятся в коде: адреса, ключи и модели меняются только в `.env`.
"""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Настройки из окружения и `.env` (лишние переменные игнорируются)."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # ==== PostgreSQL ====
    DATABASE_URL: str

    # ==== Qdrant (производный индекс) ====
    QDRANT_URL: str
    QDRANT_COLLECTION: str = "kb_chunks"

    # ==== LLM (OpenAI-совместимый протокол) ====
    # LLM_PROVIDER — только диагностика (/health, стартовый лог), на логику не влияет.
    LLM_PROVIDER: str = "local"
    LLM_BASE_URL: str
    LLM_API_KEY: str
    LLM_MODEL: str
    LLM_MAX_CONCURRENCY: int = 4
    LLM_QUEUE_MAX: int = 8
    LLM_QUEUE_TIMEOUT_SECONDS: int = 60
    LLM_REQUEST_TIMEOUT_SECONDS: int = 90
    LLM_FIRST_TOKEN_TIMEOUT_SECONDS: int = 45
    LLM_TEMPERATURE: float = 0.2
    LLM_TOP_P: float = 0.9
    LLM_MAX_TOKENS: int = 1200

    # ==== Эмбеддинги ====
    # EMBEDDING_BASE_URL — база …/v1, БЕЗ /embeddings.
    EMBEDDING_PROVIDER: str = "local"
    EMBEDDING_BASE_URL: str
    EMBEDDING_API_KEY: str = ""
    EMBEDDING_MODEL: str
    EMBEDDING_TIMEOUT_SECONDS: int = 60
    EMBEDDING_QUERY_PREFIX: str = ""
    # Размер батча и число одновременных запросов к /embeddings при индексации.
    # Дефолты 32 и 1 сохраняют прежнее последовательное поведение; для удалённого
    # API можно поднять EMBEDDING_CONCURRENCY, локальная модель часто последовательна.
    EMBEDDING_BATCH_SIZE: int = 32
    EMBEDDING_CONCURRENCY: int = 1

    # ==== Гибридный поиск (dense + sparse BM25) ====
    HYBRID_ENABLED: bool = True
    SPARSE_MODEL: str = "Qdrant/bm25"
    SPARSE_LANGUAGE: str = "russian"
    # Пусто — кэш модели в <KB_DATA_DIR>/.fastembed (переживает пересоздание контейнера).
    SPARSE_CACHE_DIR: str = ""
    # Кандидаты каждого поиска до слияния RRF; больше top-k, чтобы лексика могла
    # поднять чанк, который dense ставит за пределами итоговой выдачи.
    RETRIEVAL_DENSE_CANDIDATES: int = 100
    RETRIEVAL_SPARSE_CANDIDATES: int = 100

    # ==== Retrieval и генерация ====
    RETRIEVAL_TOP_K: int = 10
    # Калибровка 2026-12-06 (OQ-05-01): max top-1 ungrounded 0.503, нужные
    # grounded-чанки ≥ 0.534. Значение переопределяется в `.env`.
    RETRIEVAL_SCORE_THRESHOLD: float = 0.52
    CONTEXT_TOKEN_BUDGET: int = 26000
    CONTEXT_CHUNK_MAX_CHARS: int = 1500
    HISTORY_MESSAGES: int = 6
    HISTORY_MESSAGE_MAX_CHARS: int = 800
    MAX_SOURCES: int = 8
    REWRITE_ENABLED: bool = True
    # Reasoning-модель отвечает на rewrite за 5–7 с; запас на очередь и сеть.
    REWRITE_TIMEOUT_SECONDS: int = 15
    REWRITE_MAX_CHARS: int = 300
    RAG_DEADLINE_SECONDS: int = 120

    # ==== Чанкинг ====
    CHUNK_TARGET: int = 600
    CHUNK_MAX: int = 900
    CHUNK_MIN: int = 150
    CHUNK_OVERLAP: int = 150
    CHUNK_ABSOLUTE_MAX: int = 3000

    # ==== База знаний ====
    KB_DATA_DIR: str = "/data/kb"

    # ==== Сессии и лимиты ====
    SESSION_TTL_DAYS: int = 7
    CHAT_MAX_MESSAGES: int = 40
    APP_TIMEZONE: str = "Asia/Yekaterinburg"

    # ==== Служебное ====
    CONSENT_VERSION: str = "2026-11-25"
    SUPPORT_EMAIL: str = "garussm@gmail.com"
    COOKIE_SECURE: bool = True
    DEBUG: bool = False
    APP_VERSION: str = "0.1.0"


@lru_cache
def get_settings() -> Settings:
    """Вернуть настройки (кэшируются; в тестах кэш сбрасывается)."""
    return Settings()

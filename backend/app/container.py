"""Builds the application from its adapters. Used by the API and by the workers."""

from __future__ import annotations

import importlib

import httpx
from sqlalchemy.ext.asyncio import AsyncEngine

# Importing these registers every command.
from app.application import (  # noqa: F401
    buying,
    conversations,
    engineering,
    exports,
    identity,
    importer,
    masterdata,
    media,
    money,
    people,
    planning,
    review,
    stock,
    whatsapp,
)
from app.application.command_router import Application
from app.application.ports import ConversationAndAIPort, FileStorage, Services
from app.config import Settings
from app.infrastructure.ai.adapter import build_voice_ai_adapter
from app.infrastructure.ai.anomaly import PriceIsolationForest
from app.infrastructure.ai.rules import RuleBasedAssistant
from app.infrastructure.auth.security import HmacCodes
from app.infrastructure.db.store import PgDatabase
from app.infrastructure.storage.files import LocalStorage, R2Storage
from app.infrastructure.storage.workbooks import Workbooks
from app.infrastructure.tally.xml import TallyXml
from app.infrastructure.whatsapp.cloud import CloudSender


def load_ai(path: str | None, *, ai_mode: str = "", http: httpx.AsyncClient | None = None) -> ConversationAndAIPort:
    """``package.module:factory``, or the voice/AI adapter when AI_MODE is set, or built-in rules."""
    if path is not None:
        module, _, factory = path.partition(":")
        adapter: ConversationAndAIPort = getattr(importlib.import_module(module), factory)()
        return adapter
    if ai_mode:
        return build_voice_ai_adapter(http=http)
    return RuleBasedAssistant()


def build_application(settings: Settings, engine: AsyncEngine, http: httpx.AsyncClient) -> Application:
    secret = settings.auth.jwt_secret
    files: FileStorage = R2Storage(*settings.r2) if settings.storage == "r2" else LocalStorage(
        settings.local_storage_dir, settings.public_api_url, secret)
    return Application(Services(
        db=PgDatabase(engine), codes=HmacCodes(secret), files=files,
        whatsapp=CloudSender(http, settings.whatsapp_phone_number_id, settings.whatsapp_token),
        tally=TallyXml(), workbooks=Workbooks(), anomaly=PriceIsolationForest(),
        ai=load_ai(settings.ai_adapter, ai_mode=settings.ai_mode, http=http),
    ))

# apps/api/src/fidp_api/routers/models.py
"""Dynamic model discovery and live pricing router."""

from __future__ import annotations

import logging
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, Query
from fidp_contracts.catalog import ModelCatalogEntry
from fidp_contracts.settings import LlmProvider
from sqlalchemy.orm import Session

from ..dependencies import get_current_user_id, get_db
from ..security import resolve_api_key

logger = logging.getLogger("fidp_models")
router = APIRouter(prefix="/api/v1/models", tags=["models"])


@router.get("/available", response_model=list[ModelCatalogEntry])
def get_available_models(
    provider: LlmProvider,
    db: Annotated[Session, Depends(get_db)],
    user_id: Annotated[str, Depends(get_current_user_id)],
    credential_id: str | None = Query(None),
) -> list[ModelCatalogEntry]:
    """Dynamically queries provider endpoints to return live models and token pricing."""
    api_key = resolve_api_key(db, credential_id, user_id, expected_provider=provider)

    # 1. OpenRouter Live Catalog
    if provider == LlmProvider.OPENROUTER:
        try:
            with httpx.Client(timeout=10.0) as client:
                res = client.get("https://openrouter.ai/api/v1/models")
                if res.status_code == 200:
                    data = res.json().get("data", [])
                    catalog: list[ModelCatalogEntry] = []
                    for m in data:
                        pricing = m.get("pricing", {})
                        # OpenRouter prices per token; convert to per million tokens ($/Mtok)
                        prompt_cost = float(pricing.get("prompt", 0) or 0) * 1_000_000
                        comp_cost = float(pricing.get("completion", 0) or 0) * 1_000_000

                        catalog.append(
                            ModelCatalogEntry(
                                provider=LlmProvider.OPENROUTER,
                                model=m["id"],
                                display_name=m.get("name") or m["id"],
                                supports_structured_output=True,
                                max_context_tokens=m.get("context_length", 128000),
                                input_cost_per_mtok=round(prompt_cost, 4),
                                output_cost_per_mtok=round(comp_cost, 4),
                            )
                        )
                    return catalog[:100]  # Return top 100 popular models
        except Exception as exc:
            logger.warning(f"Failed to query OpenRouter live catalog: {exc}")

    # 2. OpenAI Live Model List
    if provider == LlmProvider.OPENAI and api_key:
        try:
            with httpx.Client(timeout=10.0) as client:
                res = client.get(
                    "https://api.openai.com/v1/models",
                    headers={"Authorization": f"Bearer {api_key.get_secret_value()}"},
                )
                if res.status_code == 200:
                    models_data = res.json().get("data", [])
                    chat_models = [
                        m["id"]
                        for m in models_data
                        if any(k in m["id"] for k in ("gpt-4", "o1", "o3", "gpt-3.5"))
                    ]
                    return [
                        ModelCatalogEntry(
                            provider=LlmProvider.OPENAI,
                            model=mid,
                            display_name=mid.upper(),
                            supports_structured_output=True,
                            max_context_tokens=128000,
                            input_cost_per_mtok=0.15 if "mini" in mid else 2.50,
                            output_cost_per_mtok=0.60 if "mini" in mid else 10.00,
                        )
                        for mid in sorted(chat_models)
                    ]
        except Exception as exc:
            logger.warning(f"Failed to query OpenAI live models: {exc}")

    # Fallback catalog defaults
    return [
        ModelCatalogEntry(
            provider=provider,
            model="gpt-4o-mini",
            display_name="GPT-4o Mini",
            input_cost_per_mtok=0.15,
            output_cost_per_mtok=0.60,
        ),
        ModelCatalogEntry(
            provider=provider,
            model="gpt-4o",
            display_name="GPT-4o",
            input_cost_per_mtok=2.50,
            output_cost_per_mtok=10.00,
        ),
    ]

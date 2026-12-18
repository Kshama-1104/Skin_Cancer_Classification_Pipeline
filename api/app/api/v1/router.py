"""API v1 router aggregating auth, API keys, usage, models, predictions, and admin routes."""

from __future__ import annotations

from fastapi import APIRouter

from api.app.api.v1.endpoints import models, predictions
from api.app.api_keys.router import router as api_keys_router
from api.app.auth.router import admin_router, router as auth_router
from api.app.research.router import router as research_router
from api.app.usage.router import admin_usage_router, router as usage_router


api_v1_router = APIRouter()
api_v1_router.include_router(auth_router)
api_v1_router.include_router(api_keys_router)
api_v1_router.include_router(usage_router)
api_v1_router.include_router(admin_router)
api_v1_router.include_router(admin_usage_router)
api_v1_router.include_router(models.router)
api_v1_router.include_router(predictions.router)
api_v1_router.include_router(research_router)

"""Dependency injection helpers accessing app-scoped services."""

from __future__ import annotations

from fastapi import Request

from api.app.core.config import Settings
from api.app.services.image_service import ImageValidationService
from api.app.services.inference_service import InferenceService
from api.app.services.model_registry import ModelRegistry


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_inference_service(request: Request) -> InferenceService:
    return request.app.state.inference_service


def get_model_registry(request: Request) -> ModelRegistry:
    return request.app.state.inference_service.registry


def get_image_service(request: Request) -> ImageValidationService:
    return request.app.state.image_service

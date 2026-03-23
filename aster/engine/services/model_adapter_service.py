from __future__ import annotations

from aster.engine.adapters.base_model_adapter import BaseModelAdapter
from aster.engine.models.identity import ModelDefinition
from aster.engine.models.model_io import ModelRequest, ModelResponse


class ModelAdapterService:
    def __init__(self) -> None:
        self._adapters: dict[str, BaseModelAdapter] = {}

    def register_adapter(self, provider: str, adapter: BaseModelAdapter) -> None:
        self._adapters[provider] = adapter

    def get_adapter(self, provider: str) -> BaseModelAdapter:
        adapter = self._adapters.get(provider)
        if adapter is None:
            raise KeyError(f"No adapter registered for provider '{provider}'")
        return adapter

    def generate(self, model_def: ModelDefinition, request: ModelRequest) -> ModelResponse:
        adapter = self.get_adapter(model_def.provider)
        return adapter.generate(request)

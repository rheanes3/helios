from __future__ import annotations

from abc import ABC, abstractmethod

from aster.engine.models.model_io import ModelRequest, ModelResponse


class BaseModelAdapter(ABC):
    @abstractmethod
    def generate(self, request: ModelRequest) -> ModelResponse:
        raise NotImplementedError

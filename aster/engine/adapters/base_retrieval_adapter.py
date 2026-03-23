from __future__ import annotations

from abc import ABC, abstractmethod

from aster.engine.models.retrieval_io import RetrievalRequest, RetrievalResponse


class BaseRetrievalAdapter(ABC):
    @abstractmethod
    def retrieve(self, request: RetrievalRequest) -> RetrievalResponse:
        raise NotImplementedError

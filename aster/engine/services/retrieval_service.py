from __future__ import annotations

from aster.engine.adapters.base_retrieval_adapter import BaseRetrievalAdapter
from aster.engine.models.identity import BaseIdentity
from aster.engine.models.participant import Participant
from aster.engine.models.retrieval_io import RetrievalRequest, RetrievalResponse
from aster.engine.services.policy_service import PolicyService
from aster.engine.services.session_service import SessionService


class RetrievalService:
    def __init__(self, session_service: SessionService, policy_service: PolicyService, system_policy_ids: list[str] | None = None) -> None:
        self.session_service = session_service
        self.policy_service = policy_service
        self.system_policy_ids = system_policy_ids or []
        self._adapter: BaseRetrievalAdapter | None = None

    def register_adapter(self, adapter: BaseRetrievalAdapter) -> None:
        self._adapter = adapter

    def should_retrieve(self, participant: Participant, identity: BaseIdentity, query_text: str) -> bool:
        session = self.session_service.get_session(participant.session_id)
        if session is None:
            return False
        effective_policy = self.policy_service.resolve(system_policy_ids=self.system_policy_ids, session=session, identity=identity)
        rag_enabled = self.policy_service.get_rule(effective_policy, 'rag_enabled', True)
        return bool(rag_enabled and query_text.strip())

    def build_request(self, participant: Participant, identity: BaseIdentity, query_text: str, use_rag: bool = True, max_chunks: int = 5, metadata: dict | None = None) -> RetrievalRequest:
        return RetrievalRequest(session_id=participant.session_id, query_text=query_text, participant_id=participant.participant_id, identity_id=identity.identity_id, use_rag=use_rag, max_chunks=max_chunks, metadata=metadata or {})

    def retrieve(self, participant: Participant, identity: BaseIdentity, query_text: str, use_rag: bool = True, max_chunks: int = 5, metadata: dict | None = None) -> RetrievalResponse:
        if self._adapter is None:
            return RetrievalResponse(ok=False, retrieval_text='', chunks=[], metadata={'error': 'No retrieval adapter registered.'})
        if not self.should_retrieve(participant, identity, query_text):
            return RetrievalResponse(ok=True, retrieval_text='', chunks=[], metadata={'retrieval_skipped': True})
        request = self.build_request(participant=participant, identity=identity, query_text=query_text, use_rag=use_rag, max_chunks=max_chunks, metadata=metadata)
        return self._adapter.retrieve(request)

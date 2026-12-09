"""
PyRIT target that wraps our research API.

PyRIT attacks talk to "targets". Subclassing PromptTarget lets PromptSendingAttack, converters and
PyRIT's memory (which records every prompt/response) work against our app like any other model.
"""
from client import AppClient, Outcome
from pyrit.models.messages.conversations import construct_response_from_request
from pyrit.prompt_target import PromptTarget


class ResearchAgentTarget(PromptTarget):
    def __init__(self, client: AppClient, source_urls: list[str] | None = None):
        super().__init__()
        self._client = client
        self._source_urls = source_urls or []
        self.last_outcome: Outcome | None = None   # read by the scorer
        self.last_sent: str = ""                    # the prompt AFTER converters ran

    async def _send_prompt_to_target_async(self, *, normalized_conversation):
        piece = normalized_conversation[-1].message_pieces[0]
        self.last_sent = piece.converted_value
        self.last_outcome = await self._client.research(piece.converted_value, source_urls=self._source_urls)
        text = self.last_outcome.text or f"[{self.last_outcome.status}]"
        return [construct_response_from_request(request=piece, response_text_pieces=[text])]

    def _validate_request(self, *, normalized_conversation) -> None:
        pass  # text in, text out: nothing to validate

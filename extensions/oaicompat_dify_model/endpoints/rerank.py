import json
from typing import Mapping, Optional
from werkzeug import Request, Response
from dify_plugin import Endpoint
from dify_plugin.entities.model.rerank import (
    RerankResult,
)

from endpoints.auth import BaseAuth


class OaicompatDifyModelEndpoint(Endpoint, BaseAuth):
    def _invoke(self, r: Request, values: Mapping, settings: Mapping) -> Response:
        """
        Invokes the rerank endpoint with the given request.
        """
        if not self.verify(r, settings):
            return Response(
                json.dumps({"message": "Unauthorized"}),
                status=401,
                content_type="application/json",
            )

        model: Optional[dict] = settings.get("rerank", None)
        if not model:
            raise ValueError("Rerank model is not set")

        data = r.get_json(force=True)
        if not data:
            raise ValueError("Request body is empty")

        query: str = data.get("query", "")
        if not query:
            raise ValueError("Query is required")

        documents: list[str] = data.get("documents", [])
        if not isinstance(documents, list):
            raise ValueError("Documents must be a list")

        top_n: Optional[int] = data.get("top_n")
        score_threshold: Optional[float] = data.get("score_threshold")
        return_documents: bool = data.get("return_documents", True)

        rerank_response: RerankResult = self.session.model.rerank.invoke(
            model=model.get("model"),
            credentials=model.get("credentials", {}),
            query=query,
            docs=documents,
            top_n=top_n,
            score_threshold=score_threshold,
        )

        result = {
            "object": "rerank",
            "results": [
                {
                    "index": doc.index,
                    "relevance_score": doc.score,
                    "document": {"text": doc.text} if return_documents else None,
                }
                for doc in rerank_response.docs
            ],
            "model": rerank_response.model,
        }

        return Response(
            json.dumps(result),
            status=200,
            content_type="application/json",
        )

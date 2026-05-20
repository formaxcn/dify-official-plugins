import json
from typing import Mapping, Optional
from werkzeug import Request, Response
from dify_plugin import Endpoint
from dify_plugin.entities.model.rerank import (
    RerankModelConfig,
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

        data = r.get_json(force=True)
        if not data:
            raise ValueError("Request body is empty")

        # Resolve model configuration
        model_dict = {}
        configured_rerank: Optional[dict] = settings.get("rerank")
        
        if configured_rerank and isinstance(configured_rerank, dict) and configured_rerank.get("model"):
            model_dict = dict(configured_rerank)
        else:
            # Fallback to the model parameter in the request body
            request_model = data.get("model", "")
            if request_model:
                if "/" in request_model:
                    provider, model_id = request_model.split("/", 1)
                    model_dict = {
                        "provider": provider,
                        "model": model_id,
                        "model_type": "rerank"
                    }
                else:
                    # Try to fallback to the configured LLM's provider if available
                    llm_config = settings.get("llm")
                    provider = llm_config.get("provider") if llm_config else "siliconflow"
                    model_dict = {
                        "provider": provider,
                        "model": request_model,
                        "model_type": "rerank"
                    }
            else:
                raise ValueError("Rerank model is not configured in settings, and 'model' is missing in the request body")

        query: str = data.get("query", "")
        if not query:
            raise ValueError("Query is required")

        documents: list[str] = data.get("documents", [])
        if not isinstance(documents, list):
            raise ValueError("Documents must be a list")

        # Extract and merge parameters into RerankModelConfig
        top_n: Optional[int] = data.get("top_n")
        if top_n is None:
            # Try to get top_n from model dict, or fallback to default
            top_n = model_dict.get("top_n") or 10

        score_threshold: Optional[float] = data.get("score_threshold")
        if score_threshold is None:
            # Try to get score_threshold from model dict, or fallback to default
            score_threshold = model_dict.get("score_threshold") or 0.0

        model_config_dict = {
            "provider": model_dict.get("provider"),
            "model": model_dict.get("model"),
            "model_type": "rerank",
            "top_n": int(top_n),
            "score_threshold": float(score_threshold),
        }

        return_documents: bool = data.get("return_documents", True)

        rerank_response: RerankResult = self.session.model.rerank.invoke(
            model_config=RerankModelConfig(**model_config_dict),
            query=query,
            docs=documents,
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

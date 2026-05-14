"""OpenAI-compatible proxy server for local-llm-router."""

import json
import time
import uuid
from typing import Optional

try:
    from fastapi import FastAPI, Request
    from fastapi.responses import StreamingResponse, JSONResponse
except ImportError:
    raise ImportError("Server mode requires fastapi: pip install local-llm-router[server]")

from .router import Router


def create_app(router: Router) -> FastAPI:
    app = FastAPI(
        title="local-llm-router",
        description="OpenAI-compatible proxy that routes between local and cloud LLMs",
        version="1.0.0",
    )

    @app.get("/v1/models")
    async def list_models():
        models = []
        for name, config in router.all_models.items():
            models.append({
                "id": name,
                "object": "model",
                "created": int(time.time()),
                "owned_by": config.provider,
            })
        # Add the "auto" virtual model
        models.append({
            "id": "auto",
            "object": "model",
            "created": int(time.time()),
            "owned_by": "local-llm-router",
        })
        return {"object": "list", "data": models}

    @app.post("/v1/chat/completions")
    async def chat_completions(request: Request):
        body = await request.json()
        messages = body.get("messages", [])
        model = body.get("model", "auto")
        max_tokens = body.get("max_tokens")
        temperature = body.get("temperature", 0.7)
        stream = body.get("stream", False)

        # Extract the last user message as the prompt
        prompt = ""
        for msg in reversed(messages):
            if msg.get("role") == "user":
                prompt = msg.get("content", "")
                break

        force_model = None
        if model != "auto":
            force_model = model

        # Route
        result = router.route(
            prompt,
            force_model=force_model,
            messages=messages,
            max_tokens=max_tokens,
            temperature=temperature,
        )

        if result.error:
            return JSONResponse(
                status_code=500,
                content={"error": {"message": result.error, "type": "server_error"}},
            )

        # Build OpenAI-compatible response
        response = {
            "id": f"chatcmpl-{uuid.uuid4().hex[:8]}",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": result.model,
            "choices": [
                {
                    "index": 0,
                    "message": {
                        "role": "assistant",
                        "content": result.response,
                    },
                    "finish_reason": "stop",
                }
            ],
            "usage": {
                "prompt_tokens": len(prompt.split()),
                "completion_tokens": len((result.response or "").split()),
                "total_tokens": len(prompt.split()) + len((result.response or "").split()),
            },
            "x-router": {
                "complexity": result.complexity,
                "is_local": result.is_local,
                "latency_ms": round(result.latency_ms, 1),
                "cost_estimate": result.cost_estimate,
            },
        }

        return response

    @app.get("/health")
    async def health():
        return {"status": "ok", "models": len(router.all_models)}

    @app.get("/stats")
    async def get_stats():
        stats = router.stats()
        return {
            "total_queries": stats.total_queries,
            "local_queries": stats.local_queries,
            "cloud_queries": stats.cloud_queries,
            "local_rate": stats.local_rate,
            "total_cost": stats.total_cost,
            "avg_latency_ms": stats.avg_latency,
        }

    return app

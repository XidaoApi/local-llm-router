# Example: Hybrid local + cloud routing

This example shows how to set up local-llm-router with both Ollama (local) and XiDao (cloud).

## Setup

```bash
# Install Ollama
curl -fsSL https://ollama.ai/install.sh | sh

# Pull a small model for simple tasks
ollama pull llama3.2

# Install local-llm-router
pip install local-llm-router

# Initialize config
llm-router init

# Edit config.yaml with your API keys
export XIDAO_API_KEY="your-key-here"
```

## Usage

```bash
# Simple task → routed to local model
llm-router route "Summarize: The quick brown fox jumped over the lazy dog"

# Complex task → routed to cloud model
llm-router route "Write a Python async HTTP server with rate limiting and graceful shutdown"

# Force a specific model
llm-router route "Hello" --model claude-sonnet-4-20250514

# View stats
llm-router stats
```

## As a Proxy Server

```bash
# Start the proxy
llm-router serve --port 8080

# Use from any OpenAI-compatible client
curl http://localhost:8080/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{
    "model": "auto",
    "messages": [{"role": "user", "content": "Hello!"}]
  }'
```

## Python SDK

```python
from local_llm_router import Router

router = Router.from_config("config.yaml")

# Route a simple task
result = router.route("What is 2+2?")
print(f"Sent to {result.model} (local={result.is_local})")

# Route a complex task
result = router.route("Design a distributed task queue with at-least-once delivery")
print(f"Sent to {result.model} (local={result.is_local})")

# Get stats
stats = router.stats()
print(f"Local rate: {stats.local_rate:.1%}")
print(f"Total cost: ${stats.total_cost:.3f}")
```

"""CLI interface for local-llm-router."""

import argparse
import json
import sys
from pathlib import Path

from .config import Config
from .router import Router


DEFAULT_CONFIG = """# local-llm-router configuration
models:
  local:
    - name: llama3.2
      provider: ollama
      endpoint: http://localhost:11434
      max_tokens: 4096
      cost_per_1k: 0.0

    - name: qwen2.5-7b
      provider: ollama
      endpoint: http://localhost:11434
      max_tokens: 8192
      cost_per_1k: 0.0

  cloud:
    - name: claude-sonnet-4-20250514
      provider: openai-compatible
      endpoint: https://api.xidao.online
      api_key: ${XIDAO_API_KEY}
      max_tokens: 8192
      cost_per_1k: 0.003

    - name: gpt-4.1
      provider: openai-compatible
      endpoint: https://api.openai.com
      api_key: ${OPENAI_API_KEY}
      max_tokens: 16384
      cost_per_1k: 0.002

routing:
  complexity_threshold: 0.6
  scorer: keyword-and-length
  fallback_chain:
    - qwen2.5-7b
    - claude-sonnet-4-20250514
    - gpt-4.1
  timeout_ms: 30000
  retry_attempts: 2

logging:
  format: json
  output: ./logs/routing.jsonl
  log_prompts: false
"""


def main():
    parser = argparse.ArgumentParser(
        prog="llm-router",
        description="Route prompts between local and cloud LLMs based on complexity",
    )
    sub = parser.add_subparsers(dest="command", help="Command to run")

    # init
    init_p = sub.add_parser("init", help="Create a default config file")
    init_p.add_argument("--path", default="config.yaml", help="Config file path")

    # route
    route_p = sub.add_parser("route", help="Route a single prompt")
    route_p.add_argument("prompt", nargs="?", help="Prompt text (or use --file)")
    route_p.add_argument("--file", help="Read prompt from file")
    route_p.add_argument("--config", default="config.yaml", help="Config file")
    route_p.add_argument("--model", help="Force a specific model")
    route_p.add_argument("--json", action="store_true", help="Output as JSON")

    # serve
    serve_p = sub.add_parser("serve", help="Run as OpenAI-compatible proxy")
    serve_p.add_argument("--port", type=int, default=8080, help="Port to listen on")
    serve_p.add_argument("--host", default="0.0.0.0", help="Host to bind")
    serve_p.add_argument("--config", default="config.yaml", help="Config file")

    # stats
    stats_p = sub.add_parser("stats", help="Show routing statistics")
    stats_p.add_argument("--last", default="all", help="Time period (e.g., 24h, 7d)")
    stats_p.add_argument("--config", default="config.yaml", help="Config file")

    args = parser.parse_args()

    if args.command == "init":
        path = Path(args.path)
        if path.exists():
            print(f"Config already exists at {path}")
            sys.exit(1)
        path.write_text(DEFAULT_CONFIG)
        print(f"Created config at {path}")
        print("Edit the config to set your models and API keys.")
        return

    if args.command == "route":
        prompt = args.prompt
        if args.file:
            prompt = Path(args.file).read_text()
        if not prompt:
            print("Error: provide a prompt or --file", file=sys.stderr)
            sys.exit(1)

        router = Router.from_config(args.config)
        result = router.route(prompt, force_model=args.model)

        if args.json:
            print(json.dumps(result.to_dict(), indent=2))
        else:
            loc = "LOCAL" if result.is_local else "CLOUD"
            print(f"Model:   {result.model} ({loc})")
            print(f"Complexity: {result.complexity:.3f} — {result.complexity_reasoning}")
            print(f"Latency: {result.latency_ms:.0f}ms")
            print(f"Cost:    ${result.cost_estimate:.6f}")
            if result.error:
                print(f"Error:   {result.error}", file=sys.stderr)
            else:
                print(f"\nResponse:\n{result.response}")
        return

    if args.command == "serve":
        router = Router.from_config(args.config)
        print(f"Starting local-llm-router on {args.host}:{args.port}")
        print(f"Models: {list(router.all_models.keys())}")
        router.serve(host=args.host, port=args.port)
        return

    if args.command == "stats":
        # Read from log file
        config = Config.from_file(args.config)
        log_path = Path(config.logging.output)
        if not log_path.exists():
            print("No routing logs found.")
            return

        from .result import RoutingResult
        results = []
        for line in log_path.read_text().strip().split("\n"):
            if line:
                data = json.loads(line)
                results.append(RoutingResult(
                    prompt="[log]",
                    model=data["model"],
                    is_local=data["is_local"],
                    complexity=data["complexity"],
                    complexity_reasoning=data.get("complexity_reasoning", ""),
                    strategy=data.get("strategy", ""),
                    latency_ms=data["latency_ms"],
                    cost_estimate=data["cost_estimate"],
                ))

        stats = Router.__new__(Router)
        stats_results = results
        from .router import RouterStats
        s = RouterStats(stats_results)

        print(f"\n{'Model':<30} {'Queries':>8} {'Avg $/q':>10} {'Total $':>12} {'Avg ms':>10}")
        print("─" * 75)
        for name, info in s.by_model().items():
            loc = "(local)" if info["is_local"] else "(cloud)"
            print(f"{name} {loc:<8} {info['count']:>8} ${info.get('avg_cost', 0):>8.4f} ${info['cost']:>10.3f} {info.get('avg_latency', 0):>8.0f}")
        print("─" * 75)
        print(f"Total: {s.total_queries} queries | ${s.total_cost:.3f} spent | {s.local_rate:.1%} local routing rate")
        return

    parser.print_help()


if __name__ == "__main__":
    main()

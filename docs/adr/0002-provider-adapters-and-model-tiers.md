# ADR 0002: Provider adapters and model tiers

**Status:** accepted (6 Dec 2026)

## Context

The agent should work with Claude (Anthropic) and OpenAI models, and stay current as new models are released, without code changes.

## Decision

1. **Provider adapters.** One small interface with two operations, "structured call" and "research call with web search". Each provider gets one implementation that uses its official SDK. `AnthropicProvider` is built first, `OpenAIProvider` in phase 4.
2. **Tiers, not model names.** Agents request `fast`, `balanced` or `smart`. `backend/config/models.yaml` maps each tier to a pinned model ID for each provider and preset (balanced, best quality, lowest cost), with prices.
3. **Eval-driven upgrades.** A script lists the models each provider offers and flags new ones. A new model is adopted only if it beats the current one in our evals on accuracy, cost or speed.

## Why not a unified library (for example LiteLLM)?

Unified libraries reduce providers to what they share. We would lose provider-specific strengths we rely on: Claude's citations, server-side web search and prompt caching, and OpenAI's own web search tool. Our adapters keep those features while agents stay provider-agnostic.

## Why tiers

- **Right model for the job:** the strongest model goes where judgment matters (building the decision model, writing the recommendation). Fast, cheap models go to high-volume work (reading many pages in parallel).
- **Upgrading is one line** in `models.yaml`.
- **Pinned versions** keep results reproducible and evals comparable.

## Consequences

- Each new provider costs one adapter (about a few hundred lines with tests).
- `models.yaml` prices must be kept accurate, since the cost meter depends on them.

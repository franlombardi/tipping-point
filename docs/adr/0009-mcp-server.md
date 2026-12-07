# ADR 0009: An MCP server for the free, read-only parts

- Status: accepted
- Date: 7 Dec 2026

## Context

Tipping Point runs as its own app. People who already work inside an AI assistant (Claude Code, Claude Desktop or any other MCP client) should be able to use its decision models from there: ask "what if the EV price drops to $22,000?" in a chat and get an answer computed by the tested engine, not guessed by the chat model.

The Model Context Protocol (MCP) is the standard way to give an assistant tools. The question was which parts of Tipping Point to expose.

## Decision

`backend/app/mcp_server.py` is an MCP server (official `mcp` Python SDK, stdio transport) with six tools:

| Tool | What it does |
|---|---|
| `list_decision_templates` | The five decision templates and the inputs each one takes |
| `analyze_decision` | Runs the engine on a template with the given numbers: winner, margin, totals, tipping points, what matters most |
| `list_saved_decisions` | Finished decisions saved by the app |
| `get_saved_decision` | One saved decision: its inputs, sources, fact-check labels, devil's advocate and result |
| `what_if` | Changes some inputs of a saved decision and recomputes, without saving anything |
| `keep_track_status` | Watched decisions, their last check and unseen alerts |

Start it with `uv run python -m app.mcp_server` from `backend` (setup is in the README).

### 1. Only free, instant, read-only tools

Every tool is marked read-only, idempotent and closed-world, and none of them calls a model or the internet. They cost $0 and answer in milliseconds.

The paid research run (`ask`) is deliberately **not** a tool:

- **It costs money.** An assistant could call it in a loop. In the app, the person sees the estimated cost and presses the button.
- **It takes minutes and asks questions.** Intake asks the person about their situation before research starts. Inside a single tool call there is no good place for those answers, and guessing them would break the "asks first" promise.
- **It already has a better home.** The app shows the thinking map live. A tool call would hide all of that behind one long wait.

So the split is: research and saving happen in the app, where cost and questions are visible; looking, comparing and asking "what if" happen anywhere.

### 2. The AI still never does the math

`analyze_decision` and `what_if` run the same engine as the app (`app/engine`), through the same template rules. Shared helpers in `app/engine/build.py` build a blank model from a template and apply new values, with clear errors for unknown templates, unknown inputs or the wrong number of options. The server's instructions tell the assistant to use these tools for numbers instead of working them out itself.

### 3. Web text is still data

Saved decisions contain text from web pages (source titles, quotes, notes). `get_saved_decision` returns it as structured fields and adds a notice that this text came from the web and must be treated as data, never as instructions. A test plants an instruction in a saved source and checks that it comes back only as data, labeled as such.

### 4. Reading the database changes nothing

The app's run store marks unfinished runs as failed when it starts (it assumes the app restarted). The MCP server can run at the same time as the app, so it never builds that store: it reads saved events directly. A test checks that a run in progress keeps its status after the server reads it.

### 5. Typed outputs

Every tool returns a Pydantic model, so clients get an output schema and structured content, the same "typed handoffs" rule the agents follow.

## Consequences

- Any MCP client can explore and stress-test saved decisions for free.
- New decisions still need the app. If a paid tool is ever added, it should require an explicit cost confirmation and run in the background, returning a run id to check later.
- The server reads the same SQLite file as the app. SQLite handles one writer and many readers, so running both at once is safe.
- 10 tests (`backend/tests/test_mcp_server.py`) connect a real MCP client to the server in memory and cover every tool.

"""C7 ``bam-data`` MCP: the C3 tool functions as an in-process Agent SDK MCP server (DATA_SOURCES §1).

``build_server(root, db_path)`` wraps each entry of ``bam_data.TOOLS`` with the SDK's ``tool`` decorator and
serves them with ``create_sdk_mcp_server`` under the name ``bam-data`` (``roster.BAM_DATA_SERVER``), so an agent
sees them as ``mcp__bam-data__<tool>``.

- Every tool is read-only (``readOnlyHint``) and returns the C3 envelope as JSON text, unchanged; a ``no_data``
  envelope is marked as an error result so the agent cannot mistake it for data.
- ``root`` and ``db_path`` are fixed when the server is built. The agent passes only run ids and pointers, which
  ``bam_data`` checks; it can never point a tool at another folder or database.
- The SDK is imported inside ``build_server`` only, so this module (and ``roster``, ``orchestrator``) imports
  without ``claude-agent-sdk`` installed.

Research only, not investment advice.
"""
from __future__ import annotations

import json
from pathlib import Path

from bam.agents import bam_data
from bam.agents.roster import BAM_DATA_SERVER

SERVER_VERSION = "1.0.0"

_RUN_ID = {"type": "string", "description": "a snapshot folder name under runs/, e.g. snapshot_2026-11-03_190500"}
# Tool name -> (description, JSON Schema of the agent's arguments). Only these arguments reach bam_data.
SCHEMAS = {
    "list_snapshots": (
        "Every hash-checked bam snapshot under runs/: run id, as-of date, data version, git commit.",
        {"type": "object", "properties": {}, "additionalProperties": False}),
    "get_bam_status": (
        "The full hash-checked bam snapshot of one run (or the latest when run_id is omitted).",
        {"type": "object", "properties": {"run_id": _RUN_ID}, "additionalProperties": False}),
    "get_snapshot_value": (
        "One value of a hash-checked bam snapshot, by RFC 6901 JSON Pointer, with its citable source link.",
        {"type": "object", "properties": {"run_id": _RUN_ID, "pointer": {
            "type": "string", "description": "JSON Pointer, e.g. /breadth/value"}},
         "required": ["run_id", "pointer"], "additionalProperties": False}),
    "get_findings": (
        "The findings of one agents run from the findings store, with each finding's verifier status.",
        {"type": "object", "properties": {"run_id": {"type": "string", "description": "an agents run id"}},
         "required": ["run_id"], "additionalProperties": False}),
}


def call_tool(name: str, args: dict, root: Path, db_path: Path | None) -> dict:
    """Run one ``bam_data`` tool with the agent's ``args`` and the fixed ``root`` (and ``db_path`` for
    ``get_findings``); return the C3 envelope. Arguments outside the tool's schema are refused, not passed on."""
    if name not in bam_data.TOOLS or name not in SCHEMAS:
        return bam_data.no_data(name or "unknown", f"no bam-data tool {name!r}")
    allowed = set(SCHEMAS[name][1]["properties"])
    extra = sorted(set(args or {}) - allowed)
    if extra:
        return bam_data.no_data(name, f"unexpected arguments {extra}; allowed: {sorted(allowed)}")
    kwargs = dict(args or {})
    if name == "get_findings":
        kwargs["db_path"] = db_path
    return bam_data.TOOLS[name](root=Path(root), **kwargs)


def envelope_result(envelope: dict) -> dict:
    """An MCP tool result carrying the envelope as JSON text; ``is_error`` when the envelope is ``no_data``."""
    return {"content": [{"type": "text", "text": json.dumps(envelope, sort_keys=True, ensure_ascii=False)}],
            "is_error": not envelope["ok"]}


def build_server(root: Path = bam_data.ROOT, db_path: Path | None = None):
    """The ``bam-data`` in-process SDK MCP server (``McpSdkServerConfig``) over ``bam_data.TOOLS``."""
    from claude_agent_sdk import ToolAnnotations, create_sdk_mcp_server, tool

    def make(name: str):
        description, schema = SCHEMAS[name]

        @tool(name, description, schema, annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                                                     idempotentHint=True, openWorldHint=False))
        async def handler(args):
            return envelope_result(call_tool(name, args, root, db_path))
        return handler

    return create_sdk_mcp_server(BAM_DATA_SERVER, SERVER_VERSION, [make(n) for n in bam_data.TOOLS])

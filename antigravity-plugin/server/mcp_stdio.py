"""Minimal, zero-dependency JSON-RPC 2.0 MCP stdio server with MCP Apps (SEP-1865) support."""
from __future__ import annotations

from dataclasses import dataclass
import json
import sys
import traceback
from typing import Any, Callable

SUPPORTED_PROTOCOL_VERSIONS = (
    "2025-11-25",
    "2025-06-18",
    "2025-03-26",
    "2024-11-05",
)
DEFAULT_PROTOCOL_VERSION = "2025-03-26"


@dataclass
class ToolDef:
    name: str
    description: str
    input_schema: dict[str, Any]
    handler: Callable[[dict[str, Any]], dict[str, Any]]
    title: str | None = None
    meta: dict[str, Any] | None = None


@dataclass
class ResourceDef:
    uri: str
    name: str
    mime_type: str
    reader: Callable[[], str]
    description: str | None = None
    meta: dict[str, Any] | None = None


class McpStdioServer:
    def __init__(self, name: str, version: str) -> None:
        self.name = name
        self.version = version
        self._tools: dict[str, ToolDef] = {}
        self._resources: dict[str, ResourceDef] = {}

    def add_tool(self, tool: ToolDef) -> None:
        self._tools[tool.name] = tool

    def add_resource(self, resource: ResourceDef) -> None:
        self._resources[resource.uri] = resource

    def handle_message(self, message: dict[str, Any]) -> dict[str, Any] | None:
        msg_id = message.get("id")
        method = message.get("method")
        params = message.get("params") or {}

        is_notification = "id" not in message

        if not isinstance(method, str):
            if is_notification:
                return None
            return self._error(msg_id, -32600, "Invalid Request: missing method")

        if method == "notifications/initialized" or method.startswith("notifications/"):
            return None

        if method == "initialize":
            client_version = params.get("protocolVersion")
            negotiated = (
                client_version
                if isinstance(client_version, str) and client_version in SUPPORTED_PROTOCOL_VERSIONS
                else DEFAULT_PROTOCOL_VERSION
            )
            return self._result(
                msg_id,
                {
                    "protocolVersion": negotiated,
                    "capabilities": {
                        "tools": {"listChanged": False},
                        "resources": {"subscribe": False, "listChanged": False},
                    },
                    "serverInfo": {
                        "name": self.name,
                        "version": self.version,
                    },
                },
            )

        if method == "ping":
            return self._result(msg_id, {})

        if method == "tools/list":
            tools = []
            for tool in self._tools.values():
                entry: dict[str, Any] = {
                    "name": tool.name,
                    "description": tool.description,
                    "inputSchema": tool.input_schema,
                }
                if tool.title:
                    entry["title"] = tool.title
                if tool.meta:
                    entry["_meta"] = tool.meta
                tools.append(entry)
            return self._result(msg_id, {"tools": tools})

        if method == "resources/list":
            resources = []
            for res in self._resources.values():
                entry = {
                    "uri": res.uri,
                    "name": res.name,
                    "mimeType": res.mime_type,
                }
                if res.description:
                    entry["description"] = res.description
                if res.meta:
                    entry["_meta"] = res.meta
                resources.append(entry)
            return self._result(msg_id, {"resources": resources})

        if method == "resources/read":
            uri = params.get("uri")
            if not isinstance(uri, str) or uri not in self._resources:
                return self._error(msg_id, -32602, f"Unknown resource URI: {uri}")
            res = self._resources[uri]
            try:
                text = res.reader()
                item: dict[str, Any] = {
                    "uri": res.uri,
                    "mimeType": res.mime_type,
                    "text": text,
                }
                if res.meta:
                    item["_meta"] = res.meta
                return self._result(msg_id, {"contents": [item]})
            except Exception as exc:
                return self._error(msg_id, -32603, f"Failed to read resource {uri}: {exc}")

        if method == "tools/call":
            tool_name = params.get("name")
            arguments = params.get("arguments") or {}
            if not isinstance(tool_name, str) or tool_name not in self._tools:
                return self._error(msg_id, -32602, f"Unknown tool: {tool_name}")
            if not isinstance(arguments, dict):
                return self._error(msg_id, -32602, "Tool arguments must be an object")
            tool = self._tools[tool_name]
            try:
                payload = tool.handler(arguments)
                return self._result(
                    msg_id,
                    {
                        "content": [
                            {
                                "type": "text",
                                "text": json.dumps(payload, ensure_ascii=False, indent=2),
                            }
                        ],
                        "structuredContent": payload,
                        "isError": False,
                    },
                )
            except Exception as exc:
                err_payload = {
                    "error": str(exc),
                    "error_type": type(exc).__name__,
                }
                sys.stderr.write(f"[ccc-wave-mcp] tool '{tool_name}' failed: {exc}\n")
                sys.stderr.flush()
                return self._result(
                    msg_id,
                    {
                        "content": [
                            {
                                "type": "text",
                                "text": json.dumps(err_payload, ensure_ascii=False, indent=2),
                            }
                        ],
                        "structuredContent": err_payload,
                        "isError": True,
                    },
                )

        if is_notification:
            return None
        return self._error(msg_id, -32601, f"Method not found: {method}")

    @staticmethod
    def _result(msg_id: Any, result: dict[str, Any]) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    @staticmethod
    def _error(msg_id: Any, code: int, message: str) -> dict[str, Any]:
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "error": {"code": code, "message": message},
        }

    def serve_forever(self) -> int:
        for raw_line in sys.stdin:
            line = raw_line.strip()
            if not line:
                continue
            try:
                message = json.loads(line)
                if not isinstance(message, dict):
                    response = self._error(None, -32600, "Invalid Request: expected JSON object")
                else:
                    response = self.handle_message(message)
            except json.JSONDecodeError as exc:
                response = self._error(None, -32700, f"Parse error: {exc}")
            except Exception as exc:
                sys.stderr.write(traceback.format_exc())
                sys.stderr.flush()
                response = self._error(None, -32603, f"Internal error: {exc}")

            if response is not None:
                sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
                sys.stdout.flush()
        return 0

"""Expose the evidence API to a trusted local MCP host over stdio."""

import inspect
import os
from pathlib import Path
from time import monotonic
from urllib.parse import urlsplit

import httpx
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.mcpserver.tools.base import Tool
from mcp.shared.exceptions import MCPError
from mcp.types import ToolAnnotations
from pydantic import ValidationError

from .evidence_api import Bundle, Document, DocumentVersion, Policy, Result, Search, Verification, Verify

MAX_RESPONSE_BYTES = 400_000
RESPONSE_TIMEOUT = 3

TOOLS = {
    "search_knowledge": ("search", Search, Result, "Rank authorized passages for a query."),
    "get_document": ("document", Document, Result, "Read passages from the current authorized document."),
    "get_policy": ("policy", Policy, Bundle, "Read a snapshot of named policy categories."),
    "get_document_version": ("document-version", DocumentVersion, Result, "Read passages from an authorized version."),
    "verify_evidence": ("verify", Verify, Verification, "Recheck access, status and identity of a policy snapshot."),
}


def create_server(origin, token, *, transport=None):
    url = urlsplit(origin)
    if (url.scheme not in {"http", "https"} or not url.hostname or url.username or url.password
            or url.query or url.fragment or url.path not in {"", "/"}
            or (url.scheme == "http" and url.hostname not in {"127.0.0.1", "::1", "localhost", "avyentra"})):
        raise ValueError("Configure a trusted Avyentra origin.")
    if not token:
        raise ValueError("Configure a provisioned Avyentra reader credential.")

    def registered(name, path, input_model, output_model, description):
        def call(**kwargs):
            try:
                payload = input_model.model_validate(kwargs).model_dump(mode="json")
            except ValidationError:
                raise MCPError(-32602, "Invalid evidence tool arguments") from None
            try:
                deadline = monotonic() + RESPONSE_TIMEOUT
                with httpx.Client(timeout=RESPONSE_TIMEOUT, trust_env=False, transport=transport) as client:
                    with client.stream("POST", origin.rstrip("/") + "/api/v1/evidence/" + path,
                                       headers={"Authorization": f"Bearer {token}", "Accept-Encoding": "identity"},
                                       json=payload) as response:
                        response.raise_for_status()
                        body = bytearray()
                        for block in response.iter_raw():
                            if len(body) + len(block) > MAX_RESPONSE_BYTES or monotonic() > deadline:
                                raise ToolError("Avyentra evidence response exceeds limit")
                            body.extend(block)
                return output_model.model_validate_json(body)
            except (httpx.HTTPError, ValidationError):
                raise ToolError("Avyentra evidence unavailable") from None

        call.__signature__ = inspect.Signature(
            [inspect.Parameter(key, inspect.Parameter.KEYWORD_ONLY, annotation=field.rebuild_annotation(),
                               default=inspect.Parameter.empty if field.is_required() else field.default)
             for key, field in input_model.model_fields.items()],
            return_annotation=output_model,
        )
        call.__annotations__ = {key: field.rebuild_annotation() for key, field in input_model.model_fields.items()}
        call.__annotations__["return"] = output_model
        tool = Tool.from_function(call, name=name, description=description, structured_output=True,
                                  annotations=ToolAnnotations(read_only_hint=True, destructive_hint=False,
                                                              idempotent_hint=True, open_world_hint=False))
        tool.parameters = input_model.model_json_schema()
        return tool

    async def validate(ctx, call_next):
        if ctx.method == "tools/call" and isinstance(ctx.params, dict):
            spec = TOOLS.get(ctx.params.get("name"))
            if spec:
                try:
                    spec[1].model_validate(ctx.params.get("arguments", {}))
                except ValidationError:
                    raise MCPError(-32602, "Invalid evidence tool arguments") from None
        return await call_next(ctx)

    return MCPServer("Avyentra Evidence", tools=[registered(name, *spec) for name, spec in TOOLS.items()],
                     middleware=[validate])


if __name__ == "__main__":
    create_server(os.getenv("AVYENTRA_MCP_ORIGIN", "http://127.0.0.1:8000"),
                  Path(os.environ["AVYENTRA_MCP_TOKEN_FILE"]).read_text(encoding="utf-8").strip()).run()

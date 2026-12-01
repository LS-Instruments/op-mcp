#!/usr/bin/env python3
"""
OpenProject MCP Server - SSE Transport Entry Point

This is the entry point for SSE transport (FastMCP Cloud).
Requires client API keys (MCP_API_KEYS); see src/auth.py.
"""

from src.server import mcp
from src.auth import network_transport_middleware

if __name__ == "__main__":
    # Exits with a clear message if no keys are configured (unless explicitly allowed).
    mcp.run(transport="sse", middleware=network_transport_middleware())

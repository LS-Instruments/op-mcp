#!/usr/bin/env python3
"""
OpenProject MCP Server - HTTP Transport Entry Point

Requires client API keys (MCP_API_KEYS); see src/auth.py.
"""

import os

from dotenv import load_dotenv

from src.auth import network_transport_middleware
from src.server import mcp
from src.settings import PROJECT_ROOT

# MCP_API_KEYS / MCP_ALLOW_UNAUTHENTICATED may live in .env (read by src/auth.py).
load_dotenv(PROJECT_ROOT / ".env")

if __name__ == "__main__":
    # Exits with a clear message if no keys are configured (unless explicitly allowed).
    middleware = network_transport_middleware()

    host = os.getenv("MCP_HTTP_HOST", "0.0.0.0")
    port = int(os.getenv("MCP_HTTP_PORT", "8000"))

    print("🚀 Starting OpenProject MCP Server (HTTP)")
    print(f"   Host: {host}")
    print(f"   Port: {port}")
    print(
        f"   Authentication: {'API keys' if middleware else 'DISABLED (MCP_ALLOW_UNAUTHENTICATED=1)'}"
    )

    mcp.run(transport="http", host=host, port=port, middleware=middleware)

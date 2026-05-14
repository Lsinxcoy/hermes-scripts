#!/usr/bin/env python3
"""Bridge tavily_server_mcp FastMCP to stdio for Hermes MCP."""
import os
import logging
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
os.environ['TAVILY_API_KEY'] = os.environ.get('TAVILY_API_KEY', '')

from tavily_server_mcp.tavily_mcp_server import mcp
mcp.run(transport='stdio', show_banner=False)

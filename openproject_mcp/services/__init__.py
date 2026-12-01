"""Services between the MCP tools and the OpenProject client (issue #43).

Tools validate their input, call a service, send the result through the
client and format the response. The services hold the OpenProject-specific
query logic (filter JSON; see filters.py) as pure functions, so it is unit
tested on its own and the tools stay thin adapters.
"""

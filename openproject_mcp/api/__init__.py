"""OpenProject API v3 client, split by area (issue #35).

transport.py holds the HTTP core; each other module is one gateway (a class
with that area's methods). openproject_mcp.client.OpenProjectClient combines them.
"""

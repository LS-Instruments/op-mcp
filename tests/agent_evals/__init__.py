"""The harness of the agent evals (docs/agent-evals.md, #245).

``claude plugin eval`` runs the cases in ``evals/`` here, which the runner
copies into the plugin it stages (they don't ship with the plugin); this
package gives each run its own OpenProject sandbox and checks what is in it
afterwards, without a model:

- ``opapi``: a small OpenProject API v3 client (standard library only).
- ``plan``: the plan the cases use and the states a case starts from.
- ``snapshot``: the state of a run's project, read through the API.
- ``checks``: the deterministic checks of each case on that state.
- ``cases``: which start state and which checks each case has.
- ``sandbox``: the pool of non-admin users and the per-run project.
- ``proxy``: the MCP server the plugin under test starts: op-mcp from this
  checkout, behind a stdio relay that writes the state and the checks into
  the run directory after every write.
"""

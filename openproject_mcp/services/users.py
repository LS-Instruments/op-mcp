"""User queries (issue #43)."""

from openproject_mcp.services.filters import Filter, compact, where


def list_filters(name: str | None = None, status: str | None = None) -> list[Filter]:
    """Users whose name contains a text, with a given status (e.g. "active")."""
    return compact(
        where("name", "~", [name]) if name else None,
        where("status", "=", [status]) if status else None,
    )


# Which roles can be given in a project membership (#196). A role resource
# carries only its name and ID on 14-17, so these come from the roles
# collection's own filters: "grantable" (false: the built-in "Non member" and
# "Anonymous") and "unit" ("project": project roles, "system": global roles).


def project_role_filters() -> list[Filter]:
    """Roles create_membership and update_membership can give: grantable project roles."""
    return [where("grantable", "=", ["t"]), where("unit", "=", ["project"])]


def global_role_filters() -> list[Filter]:
    """Global roles, given to a user outside any project."""
    return [where("unit", "=", ["system"])]


def builtin_role_filters() -> list[Filter]:
    """The built-in roles OpenProject applies itself ("Non member", "Anonymous")."""
    return [where("grantable", "=", ["f"])]

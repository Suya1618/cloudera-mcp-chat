"""MCP tools. Every tool runs as the authenticated caller and only reads; allow/deny decisions belong to Ranger.

One module per service. A service that is not configured registers nothing.
"""
from __future__ import annotations

from ..auth.context import directory_profile, require_user
from ..policies import Policies
from . import atlas as atlas_tools
from . import impala as impala_tools
from . import ranger as ranger_tools
from . import semantic_search as semantic_search_tools
from .toolbox import Toolbox


def register(mcp, settings, impala, http, policies: Policies | None, search, audit) -> Toolbox:
    box = Toolbox(mcp, settings, audit)
    services = [name for name, on in (("impala", impala is not None), ("ranger", bool(settings.ranger_url and http)),
                                      ("atlas", bool(settings.atlas_url and http)), ("semantic_search", search is not None)) if on]

    @box.tool("Who am I", returns={
        "user": "the signed-in user every call of this session runs as",
        "profile": "what the directory says about the user: the attributes named in LDAP_PROFILE_ATTRIBUTES. Empty without them",
        "impersonation": "true when the cluster services are asked as this user, which is the normal setting",
        "backend_auth": "how the server itself signs in to the cluster: kerberos or basic",
        "services": "the services whose tools are on: impala, ranger, atlas, semantic_search"})
    async def whoami() -> dict:
        """Report the authenticated user this session runs as and which services are available."""
        return {
            "user": require_user(),
            "profile": dict(directory_profile.get(require_user()) or {}),
            "impersonation": settings.impersonate,
            "backend_auth": settings.backend_auth,
            "services": services,
        }

    if "impala" in services:
        impala_tools.register(box, impala, policies or Policies())
    if "ranger" in services:
        ranger_tools.register(box, http)
    if "atlas" in services:
        atlas_tools.register(box, http, impala)
    if "semantic_search" in services:
        semantic_search_tools.register(box, search)
    box.check_disabled()
    return box

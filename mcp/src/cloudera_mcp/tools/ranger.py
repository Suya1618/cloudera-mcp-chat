"""Ranger Admin: the policies that decide access, who changed them, and the record of who accessed what."""
from __future__ import annotations

import datetime
import re
from typing import Any

from ..auth.context import require_user
from .toolbox import clamp, name, run

POLICY_TYPES = {0: "access", 1: "masking", 2: "row_filter"}
POLICY_TYPE_CODES = {label: code for code, label in POLICY_TYPES.items()}
ITEM_LISTS = ("policyItems", "denyPolicyItems", "allowExceptions", "denyExceptions", "dataMaskPolicyItems", "rowFilterPolicyItems")
# What a change record is about, by Ranger's own numbers
OBJECT_TYPES = {"policy": 1020, "service": 1030, "user": 1003, "group": 1002}
OBJECT_LABELS = {code: label for label, code in OBJECT_TYPES.items()}
TRANSACTION_RE = re.compile(r"^-?\d{1,25}$")   # Ranger numbers its transactions with any 64-bit value, negative ones included
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MOST_NAMED = 50


def date(value: str, what: str) -> str:
    """A day as a caller writes it (2026-12-31), in the form Ranger takes it (12/31/2026)."""
    if not value:
        return ""
    try:
        if not DATE_RE.match(value):
            raise ValueError(value)
        return datetime.date.fromisoformat(value).strftime("%m/%d/%Y")
    except ValueError:
        raise ValueError(f"{what} must be a day written YYYY-MM-DD, for example 2026-12-31") from None


def policy_summary(policy: dict) -> dict:
    named = {"users": set(), "groups": set(), "roles": set()}
    items = 0
    for key in ITEM_LISTS:
        for item in policy.get(key) or []:
            items += 1
            for kind in named:
                named[kind].update(item.get(kind) or [])
    return {
        "id": policy.get("id"),
        "name": policy.get("name"),
        "service": policy.get("service"),
        "type": POLICY_TYPES.get(policy.get("policyType"), policy.get("policyType")),
        "enabled": policy.get("isEnabled"),
        "description": policy.get("description") or None,
        "resources": {k: v.get("values") for k, v in (policy.get("resources") or {}).items()},
        "items": items,
        **{kind: sorted(values)[:MOST_NAMED] for kind, values in named.items()},
    }


def register(box, http) -> None:
    settings = box.settings

    def ranger(method: str, path: str, params: dict | None = None) -> Any:
        return http.request(method, settings.ranger_url, path, require_user(), params)

    @box.tool("List Ranger services", returns={"services": "one object per service: id, name, type, enabled"})
    async def ranger_list_services() -> dict:
        """List Ranger policy services (for example cm_hive, cm_atlas) visible to the calling user."""
        data = await run(ranger, "GET", "service/public/v2/api/service-headers")
        return {"services": [{"id": s.get("id"), "name": s.get("name"), "type": s.get("type"),
                              "enabled": s.get("isEnabled")} for s in data or []]}

    @box.tool("Search Ranger policies", arguments={
        "service_name": "search this Ranger service only, for example cm_hive; all of them when empty",
        "name_contains": "part of the policy's name",
        "database": "policies on this database",
        "table": "policies on this table",
        "user": "policies that name this user directly",
        "group": "policies that name this group directly",
        "policy_type": '"access", "masking" or "row_filter"',
        "tag": "the tag-based policies for this Atlas classification",
        "limit": "the most policies to return (1 to 500)",
        "offset": "where to start, for the next page",
    }, returns={
        "service": "the service that was searched; null for all of them",
        "total": "how many policies match, over all pages",
        "offset": "where this page starts",
        "policies": "one summary per policy: id, name, service, type (access, masking, row_filter), enabled, description, "
                    "resources, items (how many policy items), users, groups, roles (up to 50 names each)"})
    async def ranger_search_policies(service_name: str = "", name_contains: str = "", database: str = "", table: str = "",
                                     user: str = "", group: str = "", policy_type: str = "", tag: str = "",
                                     limit: int = 50, offset: int = 0) -> dict:
        """Search Ranger policies, in one service or in all of them. Filters are optional and combined with AND.

        policy_type is "access", "masking" or "row_filter". `user` and `group` find the policies that name them
        directly. `tag` finds the tag-based policies for an Atlas classification. Returns a summary per policy with
        the users, groups and roles it names; use ranger_get_policy for the full definition. `total` counts every
        match; page through them with `offset`.
        """
        if policy_type and policy_type.lower() not in POLICY_TYPE_CODES:
            raise ValueError('policy_type must be "access", "masking", "row_filter" or empty')
        size = clamp(limit, 1, 500)
        params = {"serviceName": name(service_name, "service name") if service_name else "", "policyNamePartial": name_contains,
                  "resource:database": database, "resource:table": table, "resource:tag": tag, "user": user, "group": group,
                  "policyType": POLICY_TYPE_CODES.get(policy_type.lower()), "pageSize": size, "startIndex": max(0, int(offset))}
        data = await run(ranger, "GET", "service/plugins/policies", params) or {}
        policies = [policy_summary(p) for p in data.get("policies") or []]
        return {"service": service_name or None, "total": data.get("totalCount", len(policies)), "offset": max(0, int(offset)),
                "policies": policies}

    @box.tool("Get a Ranger policy", arguments={
        "policy_id": "the policy's number: `id` in the results of ranger_search_policies",
    }, returns={
        "*": "Ranger's own record of the policy, as Ranger gives it: id, name, service, policyType, isEnabled, resources, "
             "policyItems, denyPolicyItems, rowFilterPolicyItems, dataMaskPolicyItems and the rest"})
    async def ranger_get_policy(policy_id: int) -> dict:
        """Return the full definition of a Ranger policy by its numeric id."""
        return await run(ranger, "GET", f"service/public/v2/api/policy/{int(policy_id)}")

    @box.tool("Get the Ranger roles of a user", arguments={
        "user": "whose roles; the calling user when empty. Looking up somebody else takes administrator rights in Ranger",
    }, returns={
        "user": "the user the roles belong to",
        "roles": "names of the Ranger roles the user holds, sorted"})
    async def ranger_get_user_roles(user: str = "") -> dict:
        """List the Ranger roles a user holds. Policies may grant access to a role instead of to users and groups.

        Defaults to the calling user. Looking up somebody else takes administrator rights in Ranger.
        """
        who = name(user, "user name") if user else require_user()
        data = await run(ranger, "GET", f"service/public/v2/api/roles/user/{who}")
        return {"user": who, "roles": sorted(data or [])}

    @box.tool("Search Ranger access audits", arguments={
        "user": "whose access to look for",
        "service_name": "the Ranger service, for example cm_hive",
        "access_result": '"allowed" or "denied"',
        "start_date": "from this day on, written YYYY-MM-DD",
        "end_date": "up to this day, written YYYY-MM-DD",
        "resource": "a database, or database.table",
        "access_type": "what was done, for example select",
        "exclude_service_users": "leave out the accounts of the cluster's own services",
        "limit": "the most records to return (1 to 500)",
        "offset": "where to start, for the next page",
    }, returns={
        "total": "how many records match, over all pages",
        "audits": "one object per record, newest first, under Ranger's own field names: eventTime, requestUser, repoName, "
                  "resourcePath, resourceType, accessType, accessResult (1 allowed, 0 denied), policyId, clientIP, "
                  "aclEnforcer, requestData"})
    async def ranger_search_access_audits(user: str = "", service_name: str = "", access_result: str = "",
                                          start_date: str = "", end_date: str = "", resource: str = "",
                                          access_type: str = "", exclude_service_users: bool = False,
                                          limit: int = 50, offset: int = 0) -> dict:
        """Search Ranger data-access audit records (who accessed what, allowed or denied), newest first.

        `user` is whose access to look for. access_result is "allowed" or "denied". Dates are YYYY-MM-DD. `resource`
        is a database or database.table.
        access_type is what was done (for example select). exclude_service_users leaves out the accounts of the
        cluster's own services. `total` counts every match: with limit 1 this answers "how many". Needs audit read
        permission in Ranger.
        """
        result_code = {"allowed": "1", "denied": "0", "": ""}.get(access_result.lower())
        if result_code is None:
            raise ValueError('access_result must be "allowed", "denied" or empty')
        params = {"requestUser": user, "repoName": service_name, "accessResult": result_code,
                  "startDate": date(start_date, "start_date"), "endDate": date(end_date, "end_date"),
                  "resourcePath": resource.replace(".", "/"), "accessType": access_type,
                  "excludeServiceUser": "true" if exclude_service_users else "",
                  "pageSize": clamp(limit, 1, 500), "startIndex": max(0, int(offset)), "sortBy": "eventTime", "sortType": "desc"}
        data = await run(ranger, "GET", "service/assets/accessAudit", params) or {}
        keep = ("eventTime", "requestUser", "repoName", "resourcePath", "resourceType", "accessType", "accessResult",
                "policyId", "clientIP", "aclEnforcer", "requestData")
        return {"total": data.get("totalCount"),
                "audits": [{k: a.get(k) for k in keep} for a in data.get("vXAccessAudits") or []]}

    @box.tool("Search changes made in Ranger", arguments={
        "object_type": '"policy", "service", "user" or "group"; empty for everything',
        "action": '"create", "update" or "delete"',
        "changed_by": "who made the change",
        "start_date": "from this day on, written YYYY-MM-DD",
        "end_date": "up to this day, written YYYY-MM-DD",
        "transaction_id": "the transaction_id of one change record: returns that change field by field",
        "limit": "the most records to return (1 to 500)",
        "offset": "where to start, for the next page",
    }, returns={
        "total": "how many change records match, over all pages. Not with transaction_id",
        "offset": "where this page starts. Not with transaction_id",
        "changes": "without transaction_id, one object per change, newest first: time, changed_by, action, object_type, "
                   "object_id, object_name, transaction_id. With transaction_id, one object per changed field, under "
                   "Ranger's own names: createDate, owner, objectName, action, attributeName, previousValue, newValue",
        "transaction_id": "only with transaction_id: the one that was asked for"})
    async def ranger_search_changes(object_type: str = "policy", action: str = "", changed_by: str = "", start_date: str = "",
                                    end_date: str = "", transaction_id: str = "", limit: int = 50, offset: int = 0) -> dict:
        """Search the record of changes made in Ranger (who created, updated or deleted what, and when), newest first.

        object_type is "policy", "service", "user", "group", or empty for everything. action is "create", "update"
        or "delete". Dates are YYYY-MM-DD. Each record has a transaction_id: give it back in `transaction_id` to
        see what the change was, field by field (previous and new value). Needs administrator or auditor rights.
        """
        if transaction_id:
            if not TRANSACTION_RE.match(transaction_id):
                raise ValueError("transaction_id is the number a change record carries")
            data = await run(ranger, "GET", f"service/assets/report/{transaction_id}") or {}
            keep = ("createDate", "owner", "objectName", "action", "attributeName", "previousValue", "newValue")
            return {"transaction_id": transaction_id, "changes": [{k: c.get(k) for k in keep} for c in data.get("vXTrxLogs") or []]}
        if object_type and object_type.lower() not in OBJECT_TYPES:
            raise ValueError('object_type must be "policy", "service", "user", "group" or empty')
        if action and action.lower() not in ("create", "update", "delete"):
            raise ValueError('action must be "create", "update", "delete" or empty')
        params = {"objectClassType": OBJECT_TYPES.get(object_type.lower()), "action": action.lower(), "owner": changed_by,
                  "startDate": date(start_date, "start_date"), "endDate": date(end_date, "end_date"),
                  "pageSize": clamp(limit, 1, 500), "startIndex": max(0, int(offset)), "sortBy": "createDate", "sortType": "desc"}
        data = await run(ranger, "GET", "service/assets/report", params) or {}
        return {"total": data.get("totalCount"), "offset": max(0, int(offset)),
                "changes": [{"time": c.get("createDate"), "changed_by": c.get("owner"), "action": c.get("action"),
                             "object_type": OBJECT_LABELS.get(int(c.get("objectClassType") or 0), c.get("objectClassType")),
                             "object_id": c.get("objectId"), "object_name": c.get("objectName"),
                             "transaction_id": c.get("transactionId")} for c in data.get("vXTrxLogs") or []]}

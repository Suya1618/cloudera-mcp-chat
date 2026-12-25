# Semantic Search

[Documentation](README.md) | [한국어](../ko/semantic-search.md)

In Cloudera Semantic Search (OpenSearch), Knox is the only account that may act for a user, and there is no setting to register another.
So this service alone goes through Knox, and the credentials the user sent to this server are forwarded to Knox as they are.

```
MCP client ──(user name and password, or Knox token)──▶ cloudera-mcp ──(the same credentials)──▶ Knox ──(names the user)──▶ Semantic Search
```

| Caller authentication | Setting | Example address |
|---|---|---|
| `ldap` (user name and password) | `SEMANTIC_SEARCH_URL` | `https://<knox-host>:8443/gateway/cdp-proxy-api/opensearch` |
| `knox` (Knox token) | `SEMANTIC_SEARCH_TOKEN_URL` | `https://<knox-host>:8443/gateway/cdp-proxy-token/opensearch` |

- If both settings are empty, the Semantic Search tools are not registered.
- The credentials are held only while one request is handled, and are sent only to the address above. They are not stored and not logged. The address must be `https`.
- A server that has no such address set does not hand credentials to the tools at all.
- It cannot be used with `CALLER_AUTH=none`: there are no credentials to forward. When an address is set and the caller authentication that goes with it is not switched on (`ldap` for `SEMANTIC_SEARCH_URL`, `knox` for `SEMANTIC_SEARCH_TOKEN_URL`), the server does not start.
- A user who came in with `CALLER_AUTH=oauth` cannot use it either. The sign-in server's token is for this server, so it is not passed on to Knox.
- **Where this departs from the MCP security guidance**: the MCP security guidance advises a server not to pass the credentials it received on to another service as they are. This server does so for Semantic Search only, because Semantic Search accepts only Knox as an account that acts for users. In return, the destination is tied to the Knox address set for that kind of credential, and answers that send the request elsewhere (redirects) are not followed. Where this is not acceptable, leave both addresses empty. No credentials are passed to Impala, Ranger or Atlas.
- The Knox token must be one that the topology of `SEMANTIC_SEARCH_TOKEN_URL` accepts. What decides is that topology's `JWTProvider` configuration.
  On the test cluster it was `knox.token.exp.server-managed=true`, `knox.token.audiences=cdp-proxy-token`.
  The topology that gives tokens for a Kerberos ticket had `knox.token.exp.server-managed=false`, and its tokens had no audience.
  Such a token worked for signing in to this server, but for Semantic Search Knox refused it with `HTTP 401: Unknown token` (2026-12-25).
  If a caller who came in through the bridge's Kerberos mode is to use Semantic Search as well, these settings of the two topologies have to agree.
  A token made on the Knox token page had `knox.token.exp.server-managed=true` and the audience `cdp-proxy-token`,
  and with it the sign-in and all 4 Semantic Search tools worked (2026-12-25).

## Preparing the cluster

1. In the Semantic Search configuration of Cloudera Manager, switch on **Enable Kerberos Authentication** and restart Semantic Search.
   Only then is Knox registered to act for users.
2. Check that the Knox topology above has the `OPENSEARCH` service.
3. In the OpenSearch service of Ranger, grant index permissions user by user.
4. Open `<SEMANTIC_SEARCH_URL>/_plugins/_security/authinfo` in a browser and sign in with your own user name.
   If `user_name` shows your own user name, it is ready.

## Things to know

- Index names and document counts can appear in the list even for an index the user may not read. Document contents come back only where Ranger allows.
- On a cluster that uses **document-level security**, a search and the document count (`semantic_search_count_documents`) count only the documents the user is allowed.
  With no allowed documents the answer is 0, not an error. `documents` in the index list is the count of the whole index, regardless.
  The `admin` account is not under this restriction, so check the behaviour with an account other than `admin` as well.
  On the test cluster (CDP 7.3.3, Semantic Search parcel 3.6.0_7.3.2, a technical preview) the `ranger_role` field of a document was compared with the user's Ranger roles (checked 2026-12-25).
- The index list leaves out the security audit logs of OpenSearch (`security-auditlog-<date>`, one made every day). How many were left out is in `hidden` of the result.
  The names to leave out are changed with `SEMANTIC_SEARCH_HIDDEN_INDICES` (`*` may be used; empty leaves nothing out). It keeps the list short; it does not block access.
  Asked for by its exact name, such an index is read as usual, and who may read it is for Ranger to decide.
  An index whose name starts with `.` (the bookkeeping of OpenSearch itself) is always left out, and is not counted in `hidden`. `semantic_search_describe_index` leaves the same indices out when it is asked with `*`.
- Semantic search (`neural`) needs an embedding model to be registered, and the user needs permission to run the model (an OpenSearch role).
- Hybrid search (`hybrid`) needs the index's default search pipeline (`index.search.default_pipeline`) to be set.
- The tools use no values appended to the address after `?`, and send searches and counts by POST, because Knox does not pass on the body of a GET request.
- Embedding vectors are left out of search results. A list of 17 or more numbers and nothing else is taken to be a vector.

# Authentication — OAuth 2.1 for Claude Custom Connectors (Path B)

> **Status: 🚧 Planned / not yet implemented.** This note captures the design so it
> can be built later. Today the MCP server (`src/mcp_rag/main.py`) runs **unauthenticated**
> on the FastMCP http transport (`http://<host>:<port>/mcp`) — safe for `localhost`
> only. Do **not** expose it on a public network without the auth below.

## Why OAuth (not a static token)

Claude's **custom connector UI** (claude.ai Team/Enterprise, Claude Desktop) runs an
OAuth login flow when you add a remote MCP server. For that UI to work, the server must
speak **OAuth 2.1** with:

- Protected-resource / authorization-server **metadata discovery**, and
- **Dynamic Client Registration (DCR)**.

A static bearer token (see "Simpler alternative" below) is fine for Claude Code / scripts
but does **not** satisfy the connector UI's login flow.

We do **not** build an authorization server. We delegate to a managed Identity Provider
(IdP) and let **FastMCP validate the tokens**.

## High-level design

```
Claude connector UI ──(OAuth 2.1 + DCR)──► Identity Provider (WorkOS / Auth0 / Clerk / Descope)
        │                                          │ issues JWT
        └──────── Bearer <JWT> on every call ──────┴──► MCP server (FastMCP RemoteAuth)
                                                          validates JWT → allows/denies tool call
```

- **Identity Provider (IdP):** issues and signs tokens, hosts the login page, supports DCR.
  Pick one FastMCP has a provider for: **WorkOS AuthKit, Auth0, Clerk, or Descope**.
- **FastMCP as Resource Server:** verifies the JWT (signature via the IdP's JWKS, plus
  `issuer` and `audience`) on each request and exposes the OAuth metadata endpoints Claude
  discovers. No tool code changes — auth is wired at server construction.

## Implementation steps (high-level)

1. **Create an app in the IdP.** Enable Dynamic Client Registration. Record: `issuer_url`,
   `audience` (resource identifier for this MCP server), and any client credentials.
2. **Add config** in `src/mcp_rag/config.py` (`Settings`): `auth_enabled: bool`,
   `oauth_issuer`, `oauth_audience`, plus the base public URL of this server
   (`OAUTH_ISSUER`, `OAUTH_AUDIENCE`, `MCP_PUBLIC_URL` env vars). Keep `auth_enabled=false`
   as the default so local/offline runs are unaffected.
3. **Wire FastMCP's remote-auth provider** in `src/mcp_rag/main.py`: when `auth_enabled`,
   construct the `FastMCP` instance with the IdP auth provider (issuer + audience). FastMCP
   then auto-publishes the metadata endpoints and enforces JWT validation → unauthorized
   calls get `401`.
4. **Serve over public HTTPS.** Deploy behind TLS, or tunnel for testing
   (`ngrok http <MCP_PORT>` → `https://<id>.ngrok.app/mcp`). `localhost`/plain HTTP will
   not work with the connector UI.
5. **Register in the connector UI.** Add the `https://…/mcp` URL → Claude discovers the
   auth metadata → redirects to the IdP login → on success a token is issued → connector
   goes live. Subsequent tool calls carry the JWT; FastMCP verifies it.
6. **(Optional) Use the identity.** FastMCP exposes the verified token/claims to tools, so
   per-user scoping or audit logging can key off the authenticated subject.

## Env vars to add (planned)

```bash
AUTH_ENABLED=true
OAUTH_ISSUER=https://<your-idp-issuer>/
OAUTH_AUDIENCE=<resource-identifier-for-this-mcp-server>
MCP_PUBLIC_URL=https://<public-https-host>      # what Claude connects to
```

## Simpler alternative — static bearer token (Path A)

For Claude Code or scripts (no connector-UI login needed): add a FastMCP token verifier so
every request must send `Authorization: Bearer <token>`; reject others with `401`. One env
var (`MCP_AUTH_TOKEN`), no IdP. Quicker to ship, but no per-user identity and unsupported by
the claude.ai connector OAuth flow.

## Security notes

- Never expose the current unauthenticated server beyond `localhost`.
- Keep `AUTH_ENABLED=false` default so offline/dev runs and the existing verify flow are
  unchanged; turn it on only for public deployments.
- Validate `audience` (not just signature) so tokens minted for other services are rejected.
- Terminate TLS in front of the server; tunnels are for testing only.

## References

- FastMCP authentication (remote OAuth providers, token verification)
- MCP authorization spec (OAuth 2.1, metadata discovery, Dynamic Client Registration)

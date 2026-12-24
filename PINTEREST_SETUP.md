# Pinterest integration setup

Inkrealm uses Pinterest's official API v5 and OAuth Authorization Code flow. It requests
only `boards:read` and `pins:read`; it does not create, save, or edit Pins or boards.

## Register a Pinterest app

1. Use a Pinterest business account and register an app from [Pinterest Developers](https://developers.pinterest.com/apps/).
2. Request API access and wait for Pinterest's review.
3. Add this exact redirect URI to the app configuration:
   `http://127.0.0.1:8000/pinterest/callback`
4. Review Pinterest's [OAuth setup](https://developers.pinterest.com/docs/getting-started/set-up-authentication-and-authorization/),
   [access tiers](https://developers.pinterest.com/docs/key-concepts/access-tiers/), and
   [Developer Guidelines](https://policy.pinterest.com/en/developer-guidelines).

Pinterest requires an accessible privacy policy URL when applying for API access. The
local [`/privacy`](http://127.0.0.1:8000/privacy) page is a development draft, not a public
policy URL; deploy it at a stable public address and add the operator's contact details
before submitting the app. Pinterest reviews access requests, and API capabilities or
access to non-business account data may depend on app approval and account permissions.

For Cloud Run, register the deployed HTTPS callback
`https://YOUR_CLOUD_RUN_HOST/pinterest/callback` instead. Keep the app secret in
Google Secret Manager and set `PINTEREST_APP_ID`, `PINTEREST_APP_SECRET`, and
`PINTEREST_REDIRECT_URI` as server-side Cloud Run settings. See
[`CLOUD_DEPLOYMENT.md`](./CLOUD_DEPLOYMENT.md) for cloud setup.

## Run locally on Windows

In PowerShell, from the project root, set credentials in the current terminal session and
start the app. Do not paste the client secret into source files or browser code.

```powershell
$env:PINTEREST_APP_ID = "your-pinterest-app-id"
$env:PINTEREST_APP_SECRET = "your-pinterest-app-secret"
$env:PINTEREST_REDIRECT_URI = "http://127.0.0.1:8000/pinterest/callback"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

Open `http://127.0.0.1:8000/author` and select **Connect Pinterest**. The redirect URI
must exactly match the one registered with Pinterest. The client secret remains on the
server. OAuth tokens are kept in server memory only; restarting the development server
ends the local connection and requires authorization again.

## Inkrealm accounts and workspaces

For local development, accounts and community data use SQLite and workspace data uses
local JSON files. For hosted use, configure Supabase Auth and PostgreSQL as described in
[`CLOUD_DEPLOYMENT.md`](./CLOUD_DEPLOYMENT.md). The same hosted account can switch between
Author, Reader, and Cover Artist; private workspace data is separated by account and the
community feed remains shared.

## Pinterest content handling

- Search and board requests are made only after the author asks for them, and responses
  are returned with `Cache-Control: no-store`.
- Pinterest Pins and board data are rendered for the current request only; Inkrealm does
  not write that content to its local store or browser storage.
- Every displayed Pin links to its Pinterest source. Pin content is shown without filters
  or overlays, and the integration does not imitate Pinterest's visual design.
- Disconnecting clears Inkrealm's in-memory session and asks Pinterest to revoke the
  access and refresh tokens. If Pinterest cannot confirm revocation, the page reports
  that so the user can revoke access from Pinterest directly.
- Pinterest OAuth tokens are not yet persisted between Cloud Run instances. Do not rely
  on the hosted Pinterest connection until durable encrypted token storage is added.
- Only the read scopes needed for search and viewing boards are requested. The integration
  does not automate Pinterest actions.

# ms365-mcp

App-only Microsoft 365 / Graph MCP server. Streamable HTTP, designed for use as a
remote Claude.AI connector against a fixed default user. No delegated auth, no
device flow, no MFA — uses the OAuth 2.0 client credentials flow against the
Microsoft Graph `.default` scope.

- **Auth:** MSAL `ConfidentialClientApplication` (client_credentials)
- **Targeting:** all tools hit `/users/{upn}/...`; the default UPN is set in
  `MS365_DEFAULT_UPN`, and every tool accepts an optional `upn` arg to override
  it per-call.
- **Transport:** FastMCP 2.x streamable HTTP (`mcp.run(transport="http", ...)`).
- **Stack:** Python 3.12+, uv + ruff + basedpyright + pydantic v2.

## Tool surface

72 tools across six modules:

| Module | Tools | Notes |
| --- | --- | --- |
| `tools.mail` | `list_mail_folders`, `get_mail_folder`, `create_mail_folder`, `rename_mail_folder`, `move_mail_folder`, `delete_mail_folder`, `list_messages`, `get_message`, `get_message_raw`, `update_message`, `mark_read`, `mark_unread`, `delete_message`, `move_message`, `copy_message`, `send_mail`, `create_draft`, `send_draft`, `reply_mail`, `reply_all_mail`, `forward_mail`, `list_attachments`, `get_attachment`, `bulk_move_messages`, `bulk_delete_messages`, `bulk_update_messages`, `find_messages_from` | Bulk ops use Graph `$batch` (20/req); folder ids accept well-known names (`inbox`, `sentitems`, etc.); `list_mail_folders` lists root folders by default or immediate children when given `parent_id`; `list_messages` enforces the documented `$filter`+`$orderby` restriction. |
| `tools.calendar` | `list_calendars`, `list_events`, `get_event`, `list_calendar_view`, `create_event`, `update_event`, `delete_event`, `accept_event`, `decline_event`, `tentatively_accept_event`, `get_schedule`, `find_meeting_times` | `find_meeting_times` returns a structured error — Graph blocks `findMeetingTimes` for app-only auth; use `get_schedule` and compute candidates client-side. |
| `tools.rules` | `list_inbox_rules`, `get_inbox_rule`, `create_inbox_rule`, `update_inbox_rule`, `delete_inbox_rule`, `reorder_inbox_rules` | Full `messageRulePredicates` + `messageRuleActions` schema; reorder uses `$batch`. |
| `tools.tasks` | `list_task_lists`, `create_task_list`, `update_task_list`, `delete_task_list`, `list_tasks`, `get_task`, `create_task`, `update_task`, `delete_task`, `complete_task`, `list_task_checklist_items`, `add_task_checklist_item`, `update_task_checklist_item`, `delete_task_checklist_item` | Microsoft To Do. |
| `tools.contacts` | `list_contact_folders`, `list_contacts`, `search_contacts`, `get_contact`, `create_contact`, `update_contact`, `delete_contact` | Full contact schema. |
| `tools.misc` | `get_user_profile`, `get_mailbox_settings`, `list_master_categories`, `create_master_category`, `set_automatic_replies` | Outlook master-category list/create, OOO scheduling, mailbox tz/working hours. |

## Microsoft Entra app registration

You'll do this once in the Azure portal before the server can authenticate.

1. **Entra Admin Center** → Identity → Applications → App registrations →
   *New registration*.
   - Name: `ms365-mcp`
   - Supported account types: **Accounts in this organizational directory only**
   - Redirect URI: leave blank
2. Copy the **Application (client) ID** and the **Directory (tenant) ID** from
   the Overview page → put them in `.env` as `MS365_CLIENT_ID` and `MS365_TENANT_ID`.
3. **Certificates & secrets** → *New client secret* → 24 months → copy the
   *Value* (not the Secret ID) → `MS365_CLIENT_SECRET`. Note the expiry date.
4. **API permissions** → *Add a permission* → *Microsoft Graph* → **Application
   permissions** (not delegated). Add:
   - `Calendars.ReadWrite`
   - `Mail.ReadWrite`
   - `Mail.Send`
   - `MailboxSettings.ReadWrite`
   - `Tasks.ReadWrite.All`
   - `Contacts.ReadWrite`
   - `User.Read.All`
5. Click **Grant admin consent for `<tenant>`** at the top of the API
   permissions page. Without this step the token will succeed but every API
   call will return `403 Authorization_RequestDenied`.

> [!WARNING]
> Application-level `Mail.Send` lets the service send mail **as any user in the
> tenant**. In a single-user tenant that's not a meaningful escalation, but in
> a larger tenant you should scope it down with an [Application Access
> Policy](https://learn.microsoft.com/graph/auth-limit-mailbox-access). Out of
> scope for v1.

> [!NOTE]
> `findMeetingTimes` is **not supported with application permissions**
> (Graph only allows delegated for that endpoint). The `find_meeting_times`
> tool returns a clear error directing callers to `get_schedule`.

## Local development

```bash
uv venv && source .venv/bin/activate
uv pip install -e ".[dev]"
cp .env.example .env  # fill in the secrets
uv run python -m ms365_mcp
```

Visit `http://localhost:8000/mcp` with an MCP client to verify.

### Daily workflow

```bash
uv run poe format   # ruff format + ruff check --fix + basedpyright
uv run poe check    # lint + type check (no fix)
uv run pytest
```

## Configuration

All settings come from environment variables (or a `.env` file in the working
directory). Settings are loaded by `pydantic-settings` with the `MS365_` prefix.

| Variable | Required | Default | Purpose |
| --- | --- | --- | --- |
| `MS365_TENANT_ID` | yes | — | Entra tenant (directory) ID. |
| `MS365_CLIENT_ID` | yes | — | App registration (application) ID. |
| `MS365_CLIENT_SECRET` | yes | — | Client secret *value*. |
| `MS365_DEFAULT_UPN` | yes | — | UPN inserted in `/users/{upn}/...`. |
| `MS365_HOST` | no | `0.0.0.0` | Bind address. |
| `MS365_PORT` | no | `8000` | Bind port. |
| `MS365_LOG_LEVEL` | no | `INFO` | DEBUG/INFO/WARNING/ERROR. |

## Docker

```bash
docker build -t ms365-mcp:local .
docker run --rm -p 8102:8000 --env-file .env ms365-mcp:local
```

The committed `compose.example.yaml` is the canonical example. The runtime
`compose.yaml` is gitignored so each host can pin a different image source
(local `build:` vs. `image: ghcr.io/...:latest`) without dirtying the repo.

## Deploying behind pomerium

The full setup lives in a single directory on the apps VM — the repo is
cloned in-place and a `compose.yaml` sits alongside the source tree. This
matches dockge's convention and avoids the dual-directory split we used
during the initial bring-up.

1. **Clone the repo onto apps** at `/home/apps/ms365-mcp/`:

   ```bash
   ssh apps "git clone https://github.com/UberKitten/ms365-mcp.git /home/apps/ms365-mcp"
   ```

2. **Set up env + compose** inside that same dir:

   ```bash
   ssh apps "cd /home/apps/ms365-mcp \
     && cp .env.example .env \
     && cp compose.example.yaml compose.yaml \
     && $EDITOR .env"   # fill in MS365_CLIENT_ID and MS365_CLIENT_SECRET
   ```

   `.env` and `compose.yaml` are both gitignored — they hold per-host
   secrets/config and won't appear in `git status`.

3. **Bring it up:** `docker compose up -d --build` (or trigger via dockge).
   `--build` is needed on first run because the example compose uses
   `build: .`; switch to `image: ghcr.io/uberkitten/ms365-mcp:latest` in
   `compose.yaml` once CI has published a release tag.

4. **Add a pomerium route** in `~/.config/appdata/pomerium/config.yaml`:

   ```yaml
   - from: https://ms365-mcp.ext.mwe.st
     to: http://192.168.0.16:8102
     name: MS365 MCP
     policy: *admin
     preserve_host_header: true
     mcp:
       server:
         path: /mcp
   ```

5. **Restart pomerium** to load the route: `ssh apps "docker restart pomerium"`
   (hot reload is enterprise-only).

### Updating

```bash
ssh apps "cd /home/apps/ms365-mcp && git pull && docker compose up -d --build"
```

Or once on the GHCR image path, just `docker compose pull && docker compose up -d`.

## Registering with Claude.AI

1. Anthropic console → *Connectors* (or in-app: Settings → Connectors).
2. *Add custom connector*.
3. URL: `https://ms365-mcp.ext.mwe.st/mcp`
4. Authentication: pomerium handles SSO via Google → no additional credentials
   needed in the connector configuration. (Pomerium's `mcp` integration issues
   the access token for Claude.AI's connector flow.)

## Behavioural notes

- **Filter + orderby restriction.** Graph's `/messages` endpoint requires that
  any `$orderby` property also appears in the `$filter`. The `list_messages`
  tool detects violations, drops the `$orderby`, and includes a warning in the
  response payload.
- **$search vs $orderby.** Graph silently ignores `$orderby` when `$search` is
  set; we drop it explicitly and warn.
- **Pagination.** List tools accept `max_pages` (default 1) to cap how many
  `@odata.nextLink` follows happen in a single tool call. Most list-style tools
  return up to `top * max_pages` items.
- **Mail folders.** `list_mail_folders` lists the mailbox root when
  `parent_id` is omitted. Pass a Graph folder id or well-known name such as
  `inbox` to list that folder's immediate children. It follows every
  `@odata.nextLink`; `top` controls Graph's page size, not a total-result cap.
- **Outlook master categories.** `list_master_categories` follows every
  `@odata.nextLink`; `top` controls Graph's page size. `create_master_category`
  requires a unique display name and accepts `none` or `preset0` through
  `preset24` (default `preset0`).
- **Explicit nulls in the CLI.** Nullable primitive options with non-null
  defaults expose a companion `--<option>-null` flag. For example,
  `ms365 mail list-messages --folder-id-null` selects the user-level
  `/messages` endpoint across mail folders, while omitting both folder flags
  keeps the default Inbox scope.
- **Bulk ops batch size.** Graph's `$batch` endpoint accepts up to 20 requests
  per call. Bulk tools chunk transparently and run chunks concurrently. Outlook
  service-level concurrency is capped to ~4 unordered requests per batch
  against a single mailbox; this is enforced server-side and is fine for our
  use.
- **`permanentDelete`.** `delete_message(permanent=True)` calls the action;
  available on Mail.ReadWrite app permission (v1.0). Items land in *Purges*
  and aren't user-recoverable.
- **Body retrieval.** `list_messages` does not include the body by default
  (perf). Pass `include_body=True` to add the full `body` field to each item.
- **DateTimeTimeZone.** Graph's `dateTimeTimeZone` shape is
  `{"dateTime": "2026-05-20T14:00:00", "timeZone": "Pacific Standard Time"}`.
  Pass the wall time without an offset and a time zone such as `UTC`,
  `Pacific Standard Time` or `America/Los_Angeles`.
- **All-day events.** `create_event` and `update_event` accept `is_all_day=true`
  with `dateTime` values of `YYYY-MM-DD` or local midnight in the same zone.
  The end is exclusive. For one day, omit the end on creation:
  `ms365 calendar create-event --subject Holiday --is-all-day --start 2026-12-20 --start-tz America/Los_Angeles`.
  On update, supply both bounds when setting either mode. Use `--no-is-all-day`
  with two timestamps to switch back to timed. Timed CLI zones default to UTC
  independently; with `--is-all-day`, one zone flag sets both.

## License

MIT

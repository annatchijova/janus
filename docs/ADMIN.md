# Admin CLI — approving, suspending, and rejecting companies

There is deliberately **no web-facing admin panel**. Every
`Company.status` change goes through `scripts/admin.py`, run locally
with the same `DATABASE_URL` access the backend itself uses — one fewer
privileged HTTP surface to build or defend.

## Before this existed

Clerk's `organization.created` webhook
(`backend/app/api/v1/webhooks.py`) auto-provisioned a `Company` the
instant anyone created a Clerk org — no approval step, immediately
usable. `stripe_webhook.py` had a comment claiming *"the company remains
active — admin must manually deactivate if needed"*, but nothing
implemented that: the only `is_active=False` write anywhere in the
codebase was for a `User` (membership removal), never a `Company`.

## What changed

- `Company.status` (`pending` / `active` / `suspended` / `rejected`,
  default `pending`) is the real gate now. `is_active` is left in place
  but vestigial — nothing reads it for authorization anymore.
- New signups from Clerk land `pending`. **Two separate surfaces** get
  gated, because Janus has two separate usage flows:
  - **The HR/admin dashboard** (`require_org_admin` /
    `require_clerk_user`, `backend/app/api/v1/clerk_auth.py`) — reports,
    sessions list, replay, bundle export, org insights, everything a
    company's own admin or employees can reach via Clerk auth.
  - **Taking a simulation** (`backend/app/api/v1/sim_sessions.py`'s
    `create_sim_session`) — this is a **separate, token-based,
    unauthenticated flow** keyed by an `Assignment` token, never Clerk.
    This is the one that actually matters: a suspended company's
    dashboard being blocked does nothing if its employees can still take
    simulations through an already-distributed assignment link. Both
    gates check the same `Company.status`.
- Existing companies (from before this migration) were backfilled to
  `active` — the approval gate applies to signups going forward, not
  retroactively to whoever already had access.

## Commands

```bash
python3 scripts/admin.py list-pending
python3 scripts/admin.py status <company_id>
python3 scripts/admin.py approve <company_id> --yes
python3 scripts/admin.py reject <company_id> --reason "..." --yes
python3 scripts/admin.py suspend <company_id> --reason "..." --yes
python3 scripts/admin.py reactivate <company_id> --yes
```

Every mutating command is a **dry run by default** — prints the company,
current/new status, reason, and the contact who'd be emailed, then
stops. `--yes` applies the change. `suspend` requires `--reason`.

Every action is recorded into the company's own existing tamper-evident
audit chain (`backend/app/core/audit.py`'s `audit()`, `event_type`
`company.approved` / `company.rejected` / `company.suspended` /
`company.reactivated`) — not a separate log.

## How you find out someone signed up

`backend/app/core/notify.py`'s `notify_operator()` fires from
`_handle_organization_created` the moment a brand-new company
self-provisions — who, and the exact `approve` command to run. Two
independent channels (JANUS_-prefixed, `backend/app/config.py`),
configure either or both:

- **Email** — `JANUS_ADMIN_EMAIL` + `JANUS_RESEND_API_KEY`.
- **Telegram** — `JANUS_TELEGRAM_BOT_TOKEN` + `JANUS_TELEGRAM_CHAT_ID`
  (create a bot via @BotFather; same setup steps as Phylo's, distinct
  env var names so you can point Janus and Phylo at different bots/
  chats, or reuse the same token value under both names for one shared
  inbox/chat).

Neither configured → logged to the console instead.

## Resolving the company's contact email

`scripts/admin.py`'s contact resolution finds the company's first `User`
row (its `clerk_user_id`), then calls Clerk's Backend API
(`backend/app/core/clerk_client.py`'s `resolve_clerk_email`) to get that
user's real, current email — on demand, every time, never persisted
locally. This matches Janus's own privacy discipline (`models/user.py`'s
"NEVER shared with the company" stance for individual data): the address
is fetched only for the moment it's needed to send a notification, not
stored anywhere in the database.

Requires `JANUS_CLERK_SECRET_KEY` (same secret key used elsewhere for
Clerk integration). Without it, or if the lookup fails (network error,
the user was deleted in Clerk since), the CLI prints the `clerk_user_id`
instead and skips the customer-facing notification for that run — it
never fakes an address. `status`/`approve`/`reject`/`suspend`/`reactivate`
all show you which case you're in (a real email, or a lookup failure)
*before* asking for `--yes`.

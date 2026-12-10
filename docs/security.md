# Security and Privacy

## Security objective

The Phase 1 service is a personal notification tool, not a safety or vehicle
control system. Its security goal is to prevent unauthorised users from driving
mock state/acknowledgement actions, keep Telegram credentials and personal
metadata out of the public repository and image, and limit damage if malformed
external input or a dependency fails.

No Tesla credential, vehicle identifier, vehicle location, or vehicle command
exists in Phase 1.

## Assets and sensitive data

Phase 2 adds private Tesla VIN/access configuration and optional renewable OAuth
credentials. `scripts/tesla-authorize.py` obtains tokens through browser consent;
the client secret is used only during the initial exchange and is not stored.
Refresh grants need the client ID and refresh token. Runtime rotations are kept
in a mode-0600 `tesla-tokens.json` file beside the database on its private volume.
This file is plaintext and grants account access: restrict host/backup access,
keep it outside Git/image contexts, and never print it for troubleshooting.
The stored bootstrap fingerprint detects env changes; it does not encrypt tokens.
Only one app instance may rotate these credentials. Private errors and Telegram
warnings contain fixed categories, never Tesla response bodies or request URLs.
Token expiry parsed from legacy JWTs is an unverified scheduling hint, not
signature verification or proof of access.

| Asset | Sensitivity | Storage policy |
|---|---|---|
| Telegram bot token | Secret credential | runtime environment/approved secret store only; never log or commit |
| Authorised user/chat IDs | Personal access metadata | private runtime configuration; synthetic values in examples/tests |
| SQLite database and sidecars | Personal operational metadata | private persistent volume; excluded from Git/image/public artifacts |
| Database backups | Same or greater than live database | encrypted/restricted private storage; tested retention and deletion |
| Application source/docs | Public | no credentials, IDs, VINs, locations, hostnames, IPs, or infrastructure secrets |
| CI fixtures/logs | Publicly observable | synthetic data; fake network; no production secrets |

Even if a numeric Telegram ID is not itself an authentication secret, it is
personal data and part of the allow-list, so it is not committed.

## Trust boundaries

1. **Telegram and the internet:** update JSON, callback data, HTTP status, and
   error bodies are untrusted. Communication uses outbound HTTPS.
2. **Authorisation boundary:** both `from.id` and the originating `chat.id` must
   exactly match configured integers before a command/callback is interpreted.
3. **Application process:** parses validated data, owns the bot token, and is the
   only intended SQLite writer.
4. **Host/private volume:** trusted administratively but capable of reading
   environment, database, and backups; host compromise defeats application-only
   controls.
5. **Public source and CI:** assumed visible to anyone and therefore contains
   only mock/synthetic data.

## Threats and controls

| Threat | Primary controls | Residual risk |
|---|---|---|
| Unauthorised bot command/callback | exact user and chat checks, with tests for individually mismatched IDs | authorised Telegram account/chat compromise |
| Forged or malformed callback | versioned strict parser, UUID validation, lookup existing alert, idempotent conditional update | Telegram remains an external trust dependency |
| Bot token leaked through Git/image/log | runtime injection, ignore/build-context rules, redacted errors, allow-listed logs, public CI without token | host/process inspection by privileged operator/attacker |
| SQL injection or corrupt input | parameterised SQL, enum parsing, constraints, migrations, bounded field lengths | local database corruption or compromised host |
| Replay/duplicate update | persisted Telegram offset, unique source IDs, idempotent ack | one duplicate notification at send/commit crash window |
| Denial of service via updates | long-poll limits, timeouts, bounded parsing, sequential/limited work, Telegram-side rate controls | bot can be noisy during upstream abuse/outage |
| Dependency/supply-chain compromise | minimal pinned dependencies, lock/review/update process, CI checks, small runtime image | dependency and base-image trust cannot be eliminated |
| Data disclosure in public CI | synthetic fixtures, no live APIs/secrets, no database artifact upload | contributor may accidentally add sensitive data; review still required |
| Container breakout/excess privilege | non-root, no privileged mode, no inbound port, minimal writes/capabilities | Docker/host kernel vulnerability |
| Database loss | persistent volume, supported backup and restore procedure | single-host service is not highly available |

## Telegram authorisation rules

- Missing user or chat identity is a denial.
- A correct user in the wrong chat is a denial.
- A different user in the correct chat is a denial.
- Authorisation happens before action parsing wherever possible, so an attacker
  does not learn which commands, states, or alert IDs exist.
- Denied callbacks receive a generic response and never modify SQLite.
- Once denial or malformed-input handling is terminal, the polling offset still
  advances so the same hostile update cannot be replayed indefinitely.
- `/mock`, `/status`, `/help`, and future commands use the same central
  authorizer; no handler maintains its own weaker rule.
- Callback data carries an opaque alert UUID, never a user ID, chat ID, token,
  vehicle identifier, or location.

Telegram user/chat allow-listing is access control, not end-to-end encryption.
Telegram and someone controlling the authorised account/chat can see messages.

## Credential lifecycle

- Create local runtime values outside Git; `.env.example` contains only
  non-working placeholders.
- Restrict local env-file permissions and do not include it in support bundles,
  shell history, screenshots, or public logs.
- Do not place tokens on command lines where process listings/history may expose
  them.
- Rotate the bot token through Telegram if exposure is suspected, replace the
  private runtime value, restart the service, and inspect Git history/artifacts
  before considering the incident closed.
- A token discovered in any commit must be treated as compromised even if the
  commit is later deleted.

The application validates that required values exist but must not echo values in
errors, debug representations, request URLs, or exception chains.

## Logging and privacy

Logs use an allow-list of safe fields: timestamp, severity, event name, opaque
alert ID, state names, attempt count, and coarse error category. They do not log
raw Telegram updates, message text received from users, token-bearing URLs,
configured IDs, database rows, environment mappings, locations, VINs, host IPs,
or stack traces containing HTTP request objects at normal levels.

Loan alerts include London-local times and available duration, distance and battery summaries. Exact coordinates and route points stay in the private database. Public issue reports should use synthetic data and sanitised logs.

## Public repository controls

`.gitignore` covers local environment files, databases, backups, logs and common
credential files. Container build-context exclusions are part of the planned
container work.

Public CI must not request production repository secrets for tests. A later
deployment workflow, if approved, needs a separate threat model and environment
protection rather than reusing test jobs.

## Host and deployment boundary

The service has no inbound application port in Phase 1. It needs outbound DNS
and HTTPS to Telegram. The container runs non-root and should have only its data
volume writable. OCI IAM, OS accounts, SSH, firewall rules, Docker daemon access,
disk encryption, patching, monitoring, and backup storage remain outside the
application and under operator control.

Anyone with root/Docker access can normally read container environment and
mounted data. A stronger secret manager can reduce file exposure but cannot
protect secrets from a fully compromised runtime host.

## Future-phase security gates

Tesla Fleet API adds materially higher-value credentials, vehicle identity, and
possibly location/motion data. It requires a new ADR and threat model covering
OAuth/token rotation, virtual keys and signing where applicable, least scopes,
polling/telemetry ingress, encryption, retention, and revocation based on then-
current official documentation.

Home Assistant, Nest, Android/Watch, and OpenClaw each form a new trust boundary.
The proposed OpenClaw agent receives read-only, explicitly approved monitoring
views—not bot credentials, the writable SQLite file, host shell, or vehicle
control. These integrations are not implicitly trusted because they share a
personal network.

## Security limitations

- No application can prevent actions by someone controlling the authorised
  Telegram account and chat.
- Long polling avoids an inbound webhook but does not remove reliance on
  Telegram availability and security.
- At-least-once send behaviour can expose a duplicate alert, though not new data.
- A single host/SQLite volume is not high availability.
- Phase 1 health does not attest that a real vehicle is safe, parked, or driving.

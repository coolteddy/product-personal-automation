# Next Iteration: Improvement Backlog

This is a prioritized list of improvements to discuss in the next session.
It is a backlog only; each change needs review and approval before implementation.

## Priorities

1. **Use “Tesla monitoring” in alerts.**
   Replace the old “Loan monitoring” wording in Telegram messages.

2. **Move the Tesla public-key domain to a personal domain.**
   Use `tesla.thetnaing.dev` instead of `greentech.loadberry.com`.
   Update Cloudflare DNS, OCI/Caddy HTTPS, Tesla's allowed origin and
   Fleet API domain registration. Keep the current endpoint available
   until the new endpoint is verified.

3. **Review unused Docker images on the personal OCI.**
   Inspect containers and images first. Identify images that are unused after
   Loadberry testing, then clean up only confirmed-unused images. Preserve
   active containers, their images, and all persistent volumes.

4. **Investigate repeated drive alerts.**
   Confirm whether messages with the same start time are reminders for one
   unacknowledged alert or separate alerts, and make the behavior clearer.

5. **Clarify `/status` when monitoring is off.**
   Distinguish “monitoring off” from a telemetry state of `UNKNOWN`.

6. **Add a `/history` command.**
   Show recent completed journeys and clearly mark any incomplete journey,
   using Europe/London for display.

7. **Review the reminder interval.**
   Consider making the 60-second alert reminder interval configurable.

## Resume here

Start by reviewing this list and confirming which item to work on.
Show the proposed diff and wait for approval before changing code or
infrastructure.

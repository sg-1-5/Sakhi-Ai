# Sprint 6C — Offline reminder planning

`app/reminders.py` plans period, follow-up and observation reminders only with explicit opt-in and active consent. Plans are timezone-aware, defer future reminders to the next quiet-hours end (same day for daytime windows, next day for overnight windows), and expire reminders already past due before quiet-hour handling. Exact quiet-start is inside the quiet period; exact quiet-end is eligible. No catch-up delivery is created for expired reminders. Plans use an owner plus occurrence key for idempotent mock delivery. Delivery has no transport and returns only a boolean in local memory. Consent is checked again by the execution caller. There are no real notifications, autonomous record writes or irreversible actions.

The in-memory deduplication is a demo boundary, not a durable exactly-once guarantee. DST ambiguity and persistent scheduler/outbox behavior need a jointly reviewed platform contract before integration.

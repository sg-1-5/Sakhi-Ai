# Sakhi AI local demonstration

This walkthrough uses synthetic accounts and records. The reminder and chat pages are browser-only previews. They do not schedule delivery, call the AI service, read health records or save their preview state.

## Prepare

Use Docker Desktop with its Linux engine running. From a PowerShell terminal at the repository root:

```powershell
Copy-Item .env.example .env
```

Edit the private `.env` with distinct random PostgreSQL admin, migration and runtime passwords, a random `AUTH_SECRET_KEY` of at least 32 characters, and a dedicated random 32-byte cursor key encoded as unpadded base64url in `CYCLE_HISTORY_CURSOR_KEYS_JSON`. Set `CYCLE_HISTORY_ACTIVE_KEY_ID` to that key's ID. Keep `.env` out of source control. Compose currently constructs database URLs by interpolation, so its passwords must use the URI-safe characters described in `.env.example`. Use local development origins only for local development. Never copy real health records into this demo.

```powershell
docker compose config --quiet
docker compose up -d --wait postgres
docker compose --profile migrations run --rm backend-migrate
docker compose up --build --wait
```

Run migrations before using account or period routes; application startup does not change schema. The Compose PostgreSQL service has no host port mapping. The default frontend is `http://127.0.0.1:3000`; backend and AI liveness endpoints are `http://127.0.0.1:8000/health` and `http://127.0.0.1:8001/health`. `.env` can override these host ports.

## Explore

Register with a fabricated `example.test` email and a synthetic password, then sign in. The dashboard lets you create, complete, correct and delete synthetic period records. The observation panel records optional symptom severity and flow, overflow, leakage and named-product replacement events. Leave a field blank when it was not observed; choose zero or no only when explicitly reported. Counts and overflow require a complete anchored interval with an offset-bearing start matching the selected IANA time zone. You can correct and delete observations; period linkage is optional and explicit. The calendar displays recorded dates and historical descriptive statistics; it does not predict future periods. Missing history is unknown, and incomplete pagination is labeled.

Open **Reminders demo** in the dashboard navigation. Opt-in is off by default. Turn on preview preferences, choose reminder types, adjust the IANA time zone and quiet-hour fields, then update the preview. Mark a sample item read or cancel it. These settings and items live only in the current page; no notification is delivered or scheduled.

Open **Chat demo**. Try a suggested prompt or enter a synthetic question in English, Hindi or Hinglish. All replies are fixed abstention text, and the citation area states that no sources are connected. No chat request reaches the AI service, and leaving the page clears the conversation. The separate AI service may expose offline experimental demonstrations under its own documentation; this frontend does not enable them for real user data.

Sign out using the sidebar. The browser session and page state are cleared. An expired session also redirects to login. Do not use real patient data or regard the preview as medical guidance.

## Stop safely

```powershell
docker compose down
```

This stops the application but preserves the development database volume. Do not add `-v` unless you have identified a disposable Compose project and intentionally want to destroy its data. Stop any separately launched local servers as well. Never commit `.env`, database dumps or browser captures containing private data.

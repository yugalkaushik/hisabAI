HisabAI

## Deploy a hackathon demo

The app is a single-process FastAPI service with an in-process event stream and SQLite
database. Deploy it as one web service; don't run multiple workers or replicas. The included
[Render Blueprint](./render.yaml) uses the free web-service plan, live AI settings, and the
`/health` check.

1. Push this repository to GitHub.
2. In Render, create a **Blueprint** and select this repository and the `deploy/render-demo`
   branch.
3. Add your Sarvam API key to the service's environment in Render, then deploy. The app starts
   with live AI enabled and sample AI results disabled.

The Blueprint sets `BASE_URL` to `https://hisabai-hackathon-yugalkaushik.onrender.com`.
If you change the service name, update `BASE_URL` in Render to match its public HTTPS URL.
Keep `DEMO_MODE=false`, `SAMPLE_DATA=false`, and `SIMULATED_PAYMENTS=false` in Render to use
the real API and prevent example scan results or simulated payments from appearing. In local
development, set `SIMULATED_PAYMENTS=true` to try the clearly labeled demo pay link; tapping it
updates the local ledger, but no real money moves. If the service was already deployed,
check its environment settings for overrides. Demo fixtures remain in the repository for tests,
but do not enable sample data on this deployment. Render's free filesystem is temporary, so
interactions may reset after the service sleeps or redeploys. This prototype has no login or
tenant isolation; do not use it for sensitive customer data.

Real WhatsApp reminders additionally require a Meta Cloud API access token, phone-number ID,
an approved utility template (`WHATSAPP_TEMPLATE_NAME` and `WHATSAPP_TEMPLATE_LANG`), and a
public HTTPS `BASE_URL`. Keep credentials in the local `.env` or deployment environment; never
paste them into chat. Since this prototype has no real payment-provider integration, live
WhatsApp delivery is test-only and requires `SIMULATED_PAYMENTS=true` plus
`DEMO_CUSTOMER_PHONE`; other recipients are shown only in the local preview. The linked pay page
is always labeled as a demo and does not move real money.

For a local presentation, run
`.\.venv\Scripts\python.exe scripts\seed_showcase.py`. This adds three clearly named demo
customers, synthetic QR-sales history and a supplier bill to the existing SQLite shop; it is
safe to rerun and does not delete your own customers or entries. The khata start date is moved
back only as needed so the demo loan-readiness card can be shown. Refreshing the app will not
remove the records. These figures are synthetic, not actual Paytm transactions or loan eligibility.
The seeder does not send WhatsApp messages.

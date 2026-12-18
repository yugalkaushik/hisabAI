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
On Render, `DEMO_MODE=false` and `SAMPLE_DATA=false` keep Sarvam live and disable sample scan
fallbacks. `SHOWCASE_DATA=true` adds six synthetic customers and related records on startup
without replacing existing customer data. `SIMULATED_REMINDERS=true` keeps reminder delivery in
the in-app simulator even if WhatsApp credentials are configured. `SIMULATED_PAYMENTS=true`
enables clearly labeled demo payment links; no real money moves. If the service was already
deployed, check its environment settings for overrides. Render's free filesystem is temporary:
the showcase is recreated after a restart, but user-entered records may be lost after the service
sleeps or redeploys. This prototype has no login or tenant isolation; do not use it for sensitive
customer data.

Real WhatsApp reminders additionally require a Meta Cloud API access token, phone-number ID,
an approved utility template (`WHATSAPP_TEMPLATE_NAME` and `WHATSAPP_TEMPLATE_LANG`), and a
public HTTPS `BASE_URL`. Keep credentials in the local `.env` or deployment environment; never
paste them into chat. The Render Blueprint keeps reminders simulated. A controlled live WhatsApp
test requires disabling `SIMULATED_REMINDERS`, setting `SIMULATED_PAYMENTS=true`, and configuring
`DEMO_CUSTOMER_PHONE`; delivery is restricted to that one number. The linked pay page is always
labeled as a demo and does not move real money.

For a local presentation, run
`.\.venv\Scripts\python.exe scripts\seed_showcase.py`. This adds six sample customers, synthetic
QR-sales history and a supplier bill to the existing SQLite shop; it is safe to rerun and does not
delete your own customers or entries. `SHOWCASE_DATA=true` applies the same additive seed on app
startup. The khata start date is moved back only as needed so the demo loan-readiness card can be
shown. Refreshing the app will not remove the records. These figures are synthetic, not actual
Paytm transactions or loan eligibility. The seeder does not send WhatsApp messages.

HisabAI

## Deploy a hackathon demo

The app is a single-process FastAPI service with an in-process event stream and SQLite
database. Deploy it as one web service; don't run multiple workers or replicas. The included
[Render Blueprint](./render.yaml) uses the free web-service plan, demo fixtures, sample data,
and the `/health` check.

1. Push this repository to GitHub.
2. In Render, create a **Blueprint** and select this repository and the `deploy/render-demo`
   branch.
3. After the first deploy, open the service URL. The demo is public and starts with sample
   data. Use **Reset demo** to restore the seed data.

The Blueprint sets `BASE_URL` to `https://hisabai-hackathon-yugalkaushik.onrender.com`.
If you change the service name, update `BASE_URL` in Render to match its public HTTPS URL.
`DEMO_MODE=true` avoids external AI calls; add `SARVAM_API_KEY` in Render only if you want
live Sarvam features. Render's free filesystem is temporary, so interactions may reset after
the service sleeps or redeploys. This prototype has no login or tenant isolation; use only
its fictional demo data.
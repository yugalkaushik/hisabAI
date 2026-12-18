HisabAI

## Deploy a hackathon demo

The app is a single-process FastAPI service with an in-process event stream and SQLite
database. Deploy it as one persistent web service; don't run multiple workers or replicas.
The included [Render Blueprint](./render.yaml) configures a persistent disk, demo fixtures,
sample data, and the `/health` check.

1. Push this repository to GitHub.
2. In Render, create a **Blueprint** and select this repository. Use a paid instance plan
   that supports persistent disks; the SQLite database must live on that disk.
3. After the first deploy, open the service's `/health` URL. The demo is public and starts
   with sample data. Use **Reset demo** to restore the seed data.

The Blueprint sets `BASE_URL` to `https://hisabai-hackathon-yugalkaushik.onrender.com`.
If you change the service name, update `BASE_URL` in Render to match its public HTTPS URL.
`DEMO_MODE=true` avoids external AI calls; add `SARVAM_API_KEY` in Render only if you want
live Sarvam features. Do not configure real customer or payment data: this prototype has no
login or tenant isolation.
# Deploy PyQNova

Import this repository into Vercel and set **Root Directory** to `web_platform`,
with the **FastAPI** framework. Leave build/output overrides at their defaults.
The app includes its question images, extracted option images and character art.

## Environment and database

Set `DATABASE_URL`, `SECRET_KEY`, `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`
in Vercel. Generate a random session secret; never commit actual credentials.
The previously committed database password must be rotated if still in use.

Restore your existing PostgreSQL schema and question data into the hosted database
before starting the app. A Git push does not migrate PostgreSQL. Startup only
creates the two AI coverage tables; it does not seed questions or create the full
application schema. Import the complete database schema, including `users`,
`user_progress`, `notebooks`, `notebook_questions` and `neet_pyqs`.
Do not publish database dumps or real user records in this repository.

Register `https://YOUR-DOMAIN/auth/callback` in your Google OAuth client.
Google login and hosted database connectivity still require verification after
those environment variables and the database import are configured.

## Runtime behavior

- Development auto-login is disabled by default and always disabled on Vercel.
- Ollama/RAG routes are disabled by default and on Vercel. Local experimental RAG
  files and model stores are not part of this deployment.
- Vercel uses the committed `data/trends.json`; refresh it locally with
  `python -m scripts.compute_trends` from `web_platform`, then commit the result.
- Local `.env` settings are loaded only outside Vercel.
- For local development: install `requirements.txt`, configure `.env`, then run
  `python -m uvicorn main:app --host 127.0.0.1 --port 8000` from `web_platform`.

## Release checks

Verify `/health`, Google login, chapter lists, question/option images, math
formatting, answer persistence across sessions, and mock test navigation.

Known existing limitation: notebooks are shared across users in the current
schema/API. User ownership and authorization need implementation before treating
notebook content as private in a public multi-user release.

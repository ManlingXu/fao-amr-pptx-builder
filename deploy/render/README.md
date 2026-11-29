# PPT Builder Studio on Render Free

Deploy `render.yaml` as a Blueprint to create one free Node web service and one free PostgreSQL database in Frankfurt. The Blueprint asks for `OPENAI_API_KEY` in the Render dashboard. Use a project key that can call `gpt-6.2-sol`. The key stays on the server. Render supplies `DATABASE_URL` and the public origin. The Teams view is at `/`, Developer at `/studio` and the original-file finder opens inside the conversation. Check `/api/live/status` for `available: true` before sharing the URL.

Live GPT uses the request database for idempotency, session isolation and a brief cooldown. The service has no application-level total or per-visitor turn allowance. Live model requests are billed to the host’s OpenAI project. The public evidence and offline browser mode remain available while live GPT is unavailable.

Render Free sleeps after 15 minutes of inactivity and wakes on the next visit, usually in about one minute. Free PostgreSQL expires 30 days after creation. For recurring live testing beyond that window, use the separate Cloudflare Workers + D1 deployment package or arrange durable database hosting before expiry. [Render free-service terms and limits](https://render.com/docs/free)

Installation fetches the approved NSA presentation template over HTTPS, checks its fixed length and SHA-256, and packages it with the app. At runtime the browser loads that template from the Render service.

For a local preview, run `npm ci` and `npm start`, then open `http://127.0.0.1:10000/`. To exercise the live path, supply a persistent `DATABASE_URL` and the model key as server environment variables.

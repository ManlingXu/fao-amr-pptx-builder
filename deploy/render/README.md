# PPT Builder Studio on Render Free

Deploy `render.yaml` as a Blueprint to create one free Node web service and one free PostgreSQL database in Frankfurt. The Blueprint asks for `OPENAI_API_KEY` in the Render dashboard. Use a project key that can call `gpt-6.2-sol`. The key stays on the server. Render supplies `DATABASE_URL` and the public origin. The Teams view is at `/`, Developer at `/studio` and the Evidence Library at `/library/`. Check `/api/live/status` for `available: true` before sharing the URL.

The default grant is **20 accepted live turns across all visitors**. This new database tracks its own usage. If an earlier site is still serving users, its calls can incur additional OpenAI charges. Set `LIVE_TOTAL_TURN_LIMIT` to your intended remaining allowance. The public library and browser edition work while live GPT is unavailable. Grant counts survive a web-service restart. Database outages pause live GPT.

Render Free sleeps after 15 minutes of inactivity and wakes on the next visit, usually in about one minute. Free PostgreSQL expires 30 days after creation. For recurring live testing beyond that window, use the separate Cloudflare Workers + D1 deployment package or arrange durable database hosting before expiry. [Render free-service terms and limits](https://render.com/docs/free)

For a local preview, run `npm ci` and `npm start`, then open `http://127.0.0.1:10000/`. To exercise the live path, supply a persistent `DATABASE_URL` and the model key as server environment variables.

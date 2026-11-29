# Run PPT Builder Studio on Cloudflare Workers

The same Worker serves the Teams and Developer views and their same-origin API. Use the Studio source tree containing `scripts/build.mjs`, `src/live.mjs`, `drizzle/` and the shipped Sites manifest. The build embeds the web assets in one JavaScript module. The Cloudflare deployment uses the Wrangler configuration below.

## Build and preview

From the Studio repository root, use Node 22 or later.

```sh
npm ci
npm run build
npm run dev -- --port 5173
```

Open `http://localhost:5173/` or `http://localhost:5173/studio`. The preview applies the production SQL migration to a local D1 database. From another terminal, run `curl http://localhost:5173/api/live/status`. With no model key, expect `databaseBound: true` and `reason: "missing_key"`; this request makes zero model calls.

## Deploy to a Cloudflare account

Use Wrangler 4 with an account that can deploy Workers and manage D1. Run these commands from the repository root. The config paths are relative to the **root copy** of the example.

```sh
npx wrangler@4 d1 create ppt-builder-studio --no-update-config
cp deploy/cloudflare/wrangler.example.json wrangler.json
```

For an existing database, use its UUID directly. In `wrangler.json`, replace `REPLACE_WITH_YOUR_D1_DATABASE_UUID` with that UUID. Keep the binding named `DB`. Set the Worker name to the name you want to publish.

```sh
npx wrangler@4 d1 migrations apply DB --remote
npx wrangler@4 deploy
npx wrangler@4 secret put OPENAI_API_KEY
```

Enter your OpenAI project key at Wrangler’s prompt. The example selects `gpt-6.2-sol`. Check `/api/live/status` for `available: true` after setup. The endpoint verifies the key binding and the request database. The provider project needs access to Sol and sufficient credit. When migrating, preserve the database and request namespace to retain prior replay protection.

## Evidence and PowerPoint files

This moves the Studio origin. Online evidence checks and standard PowerPoint downloads still use the public [AMR Evidence Library](https://amr-evidence-library.light-sun-3036.chatgpt.site/). Studio has a bundled copy of 40 checked records for availability failures, and the browser applies a private template locally. To remove all `chatgpt.site` dependencies, also deploy the evidence service and its public source pages, then update its canonical links and the Studio endpoint and citation origin checks in `src/live.mjs`, `src/evidence-fallback.mjs` and `dist/live-chat.js`. Check any other static links with `git grep chatgpt.site` and test a source-page link and an exported presentation.

GitHub Pages can host the browser demo. Live GPT additionally needs a server for the Responses API key and a durable request database. The current API expects the same origin as the UI.

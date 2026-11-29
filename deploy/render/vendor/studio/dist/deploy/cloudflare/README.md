# Deploy PPT Builder Studio to Cloudflare

Use the Studio source directory, Node.js 24 or later and a Cloudflare account with Worker and D1 permissions. Deploy the companion AMR Evidence Library to its own HTTPS origin. Studio can preview its offline sample before you connect the library or OpenAI.

## Prepare two public origins and D1

1. From the Studio source directory, install the pinned dependencies with `npm ci`.
2. Authenticate Wrangler with your Cloudflare account. Create a D1 database with `npx wrangler d1 create ppt-builder-studio --no-update-config`, or select an existing database. Record its UUID.
3. Configure the two HTTPS origins and D1 identifier. Substitute the actual URLs and UUID in the example.

```sh
npm run configure -- --library-origin https://library.example.org --studio-origin https://studio.example.org --database-id YOUR_D1_UUID
npm test
npm run check:static
```

The command saves the public values in the root `wrangler.json`. It accepts `PUBLIC_LIBRARY_ORIGIN`, `PUBLIC_STUDIO_ORIGIN`, `D1_DATABASE_ID` and `STUDIO_WORKER_NAME` as environment variables. A configured database ID is required for a remote migration. The D1 binding name is `DB`. The committed example calls the Worker `ppt-builder-studio`. If needed, add `--worker-name your-worker` to the configure command. Configure any branded custom domain routing in Cloudflare. Build with the same public origins as the companion library.

## Preview or publish

Use `npm run dev` for the local preview, which uses a separate local D1 and runs the SQL migration automatically. The preview accepts `--port` and optional `--bindings /private/path/bindings.json`. The latter accepts a local JSON map of string bindings. Keep local secrets outside the source package.

To publish in your account run the following commands from the Studio directory:

```sh
npm run db:migrate
npm run deploy
npx wrangler secret put OPENAI_API_KEY
```

Supply the organization’s authorized OpenAI project key at the secret prompt. It is used only by the Worker. The public Worker bundle embeds static assets, and the root Wrangler config file and secrets are excluded from those assets. The bundled `wrangler.example.json` is an unconfigured example.

## Verify after deployment

Open `/api/live/status` on the Studio origin. With a migrated D1 database and sufficient allowance, it reports `databaseBound: true`. Before key entry it reports `reason: "missing_key"`. Binding the key enables the live route. A successful real conversation also depends on project access to `gpt-6.2-sol` and available API credit. The status request never calls a model. Open the chat, create a small deck using a supported topic, then inspect its evidence link and download.

The default grant `live-demo-v1` permits 20 total distinct live turns across visitors. Retries with the same request ID use the existing result when available. A fresh database begins with zero reservations. To continue a previous demonstration allowance, set `LIVE_TOTAL_TURN_LIMIT` to the remaining number of turns on the new database before enabling the key. Keep the same grant name on subsequent deployments that share the database. The cap measures conversation turns, not API calls or money.

Live conversation requests require a matching browser origin and use a session cookie. The browser and server both restrict library-hosted PowerPoint downloads to the configured evidence origin and deck endpoint. The standard download still needs the evidence Worker when the citation lookup uses the bundled fallback notes. Browser-authored deck files and private templates are created locally.

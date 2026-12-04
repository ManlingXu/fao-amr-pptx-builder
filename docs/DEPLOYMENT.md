# Deployment and operator handover

## Leadership browser access on the public demonstration

The public Node gateway serves the Teams browser workspace at `https://amr-studio-demo.onrender.com/`. It forwards permitted requests to the fixed Docker staging origin with its server credential. A presenter opens the public URL on a desktop or phone and enters the leadership password. Each sign-in creates a private, temporary draft. The presenter should download completed files before signing out or before the engine restarts.

Configure `PPT_LEADERSHIP_GATEWAY_TOKEN` on both services using the same random value of at least 32 characters. On Docker, configure a distinct `PPT_LEADERSHIP_PASSWORD` of at least 16 characters, and `PPT_LEADERSHIP_EXPIRES_AT` as a timezone-aware ISO timestamp. Keep the existing controlled-use release, participant password and server-side OpenAI credential. The first valid leadership login on each boot verifies the evidence release and cumulative phase settlement, then checks availability of the fixed GPT-6.2 Sol planner. The production database reserves each paid request before dispatch. Interrupted requests keep their full reservation. The staged operator phase cannot activate while the leadership configuration is present.

Through the gateway, an anonymous `GET /api/status` should return `leadershipGateway: true`, `requiresLogin: true` and `nativeAgent: false`, without a session cookie. After sign-in, `role` is `leadership`, `nativeAgent` is true while local planning is available, and `personalTrial` is null. The four-turn personal session uses its separate staging entry. A restart ends browser sessions. The next sign-in opens a fresh draft and any subsequent provider dispatch still requires the production ledger.

The public gateway also owns the secured spending endpoint and the two production leadership tables in the existing Frankfurt Postgres database. An operator initializes the tables once against the SHA-256 of the closed 180-attempt receipt. A restart can only read the existing grant. Every model dispatch reserves at most USD 0.818 before contacting the provider. A measured response releases the excess. A failed response or interrupted settlement keeps its reservation. An authenticated ledger audit returns aggregate amounts in integer billionths of a dollar. The proof of funding includes USD 1.27636485 metered and USD 1.69 held from the closed phase. With the database unavailable or the access window expired, the dispatcher fails closed. Keep presenter passwords and gateway credentials outside source control. The original OpenAI and database credentials stay in their existing Render environments.

Before cutover, check the candidate at the engine with the production gateway identity, test the fixed public routing and verify the saved previous production deploy. Deploy the reviewed engine first and the original Node service second. Verify the public user experience on the canonical hostname, including both an anonymous and a signed-in browser. To recover, roll the original service back to its saved build artifact, or redeploy a version-controlled restoration of its original Git tree. The leadership grant tables are independent of the legacy public database schema. Do not truncate or reinitialize them on rollback. Confirm the original homepage, library, export and health endpoint. [Render rollback behavior](https://render.com/docs/rollbacks)


On 4 December 2026, the candidate passed offline tests for separate drafts, replay of an interrupted request, expiry, sign-in throttling and rejection of an untrusted gateway. A headless Edge rehearsal at 1440 × 900 and 390 × 844 opened the shipped sign-in form and retried a chat with its original request ID, using fixture replies. [Browser access tests](../tests/test_leadership_access.py) · [Staging bridge tests](../deploy/render/native-teams.test.mjs)

## Repository-built native staging

Use the separate [staging Blueprint](../deploy/render/native-staging.repo.yaml) on the reviewed candidate branch. It creates one Free Docker web service. Its operator password and evaluation token are service secrets. Render resolves the OpenAI key reference from the existing demonstration service in the same workspace. [Blueprint service references](https://render.com/docs/blueprint-spec.md#referencing-service-properties)

1. For the first deployment, enter `transfer` for `PPT_STAGE_MODE` and `pending` for both digest variables. Generate independent random values for the reviewer password, evaluation token and upload token. Use at least 32 characters for both tokens. Generate 32 random bytes, base64 encoded, for `PPT_STAGE_CAPSULE_KEY`. Supply that key to the local seal process and the staging service through private environment variables.
2. From the repository root, seal the approved release with the command below. Supply the directory containing the exact three release files, the semantic model trained against that SQLite snapshot, and the 12 approved JSON/PNG pairs. Sealing checks the repository's receipt, model binding and pilot pins. Record the ciphertext SHA-256, manifest SHA-256 and size printed to standard output. The operator retains the encrypted file and its secret key separately for recovery.

```powershell
python -m scripts.stage_capsule seal --release $releaseDir --semantic $semanticFile --pilot $pilotDir --out $sealedFile
```

3. Use the actual staging HTTPS origin from Render. Upload the sealed file via the one-use transfer route. A first successful PUT returns 201. Repeating the same digest returns 204. The receiver accepts up to 64 MiB, checks the digest and publishes the ciphertext atomically.

```powershell
$transferHeaders = @{Authorization = "Bearer " + $env:PPT_STAGE_UPLOAD_TOKEN}
Invoke-WebRequest -Method Put -Uri "$stageOrigin/stage-capsule/$capsuleSha" -Headers $transferHeaders -InFile $sealedFile -ContentType 'application/octet-stream' | Select-Object StatusCode
```

4. On the staged service, merge the three non-secret values below. The Render connector's **Update environment variables** operation accepts all three in one call. With the API, use the per-variable endpoint as shown. The mode goes last. Trigger one build of the reviewed commit after checking for an existing deployment. [Single-variable update](https://api-docs.render.com/reference/update-env-var), [Deploy CLI](https://render.com/docs/cli.md#deploys-create-service_id)

```powershell
$controlHeaders = @{Authorization = "Bearer " + $env:RENDER_API_KEY}
$configs = [ordered]@{PPT_STAGE_CAPSULE_SHA256=$capsuleSha; PPT_STAGE_MANIFEST_SHA256=$manifestSha; PPT_STAGE_MODE='native'}
foreach ($config in $configs.GetEnumerator()) {
    $value = @{value=$config.Value} | ConvertTo-Json
    Invoke-RestMethod -Method Put -Uri "https://api.render.com/v1/services/$stageId/env-vars/$($config.Key)" -Headers $controlHeaders -ContentType application/json -Body $value | Out-Null
}
render deploys create $stageId --commit $reviewedCommit --wait --output text --confirm
```

5. Confirm the new service passes `/healthz`, enforces reviewer login, and returns the original ciphertext for GET or HEAD at its digest URL. The native image contains the sealed file. At startup the application authenticates AES-256-GCM and verifies every member's size and digest before making a private release directory. Native rebuilds fetch the pinned ciphertext from the running native service. A rollback to a prior native deployment uses that image's embedded pins and capsule with its corresponding key. If the bootstrap instance loses its ephemeral upload before promotion, upload the original sealed file again.

Activation requires an authenticated reviewer session and the independent operator token. Retain the attempt journal to reconcile uncertain dispatches.

### Owner browser access to controlled staging

The private owner HTML page has separate buttons for the offline participant workspace and the signed GPT-6.2 Sol review. Opening the page submits zero prompts. The Sol button activates or resumes the existing boot-bound grant. The page shows the remaining maximum from the release's reconciled receipt. The server checks its current ledger before offering the two-step Sol profile. Sign out in Teams to end that grant. The four-turn personal trial has its own explicit sign-in on the staging website.

On the prepared Windows computer, run the following operator command from the matching checkout as the owner. Use the existing restricted signer directory and access file. Place the generated HTML in a directory restricted to that user, outside Git. Keep the helper running while the owner opens sessions. After restarting it, reopen the same HTML file to load its refreshed local access secret.

```powershell
python -m scripts.owner_browser --private "$ownerSignerDirectory" --access "$stagingAccessFile" --entry "$privateEntryHtml"
```

The helper binds to `127.0.0.1:8769`. An explicit button click signs in with the protected participant credential or uses the original phase signer and its exclusive issuance marker. A one-use code valid for 60 seconds transfers the existing session to the staging browser over a form POST. The browser receives a secure HTTP-only session cookie. A staging restart invalidates sessions and transfer codes. Reconcile a previously issued grant before attempting further paid access. On another device, or while the helper is unavailable, open staging and choose **Offline workspace** with the participant password. [Owner helper](../scripts/owner_browser.py) · [Staging](https://amr-teams-controlled-staging-uq1u.onrender.com/)

### Personal Teams trial on the remaining allowance

The staging continuation carries 15 settled Responses attempts totaling USD 0.01357155. The 12 image attempts exhaust the vision allowance. The three earlier planning attempts, usage, latencies, provider IDs and original release are fixed in the [continuation receipt](../examples/corpus_release/staging-continuation.json). Staging verifies the receipt at startup of the evaluation and includes the original rows in each audit. Up to 21 further planning requests fit within the shared 36-call ceiling, subject to the same USD 3 reservation check.

The native staging image sets `PPT_AGENT_CONTINUATION_REQUIRED=1`. Render hosts also require continuation mode. Keep `PPT_AGENT_ACTIVATION_DISABLED` unset or zero for the approved activation. The authenticated operator first requests `/api/evaluation/challenge`. The continuation runner signs the challenge with the protected one-time Ed25519 key and submits the signature with the six original private observations to `/api/evaluation/activate`. The server validates the exact observation set, image, model, prompt, schema and objective records before importing the paid attempts. The signer commits the boot/session target and consumes the private key. A restart needs a different signature, which the consumed signer cannot issue.

Each of the six original comparison messages has at most two model steps. After the six messages, an authenticated close may hand the remaining balance to one personal session with up to three model steps per turn. Send `{"allowPersonal":false}` on close to seal the balance without a personal handoff. Setting `PPT_AGENT_ACTIVATION_DISABLED=1` on a future deployment also disables its challenge and activation endpoints. Existing active-session rights expire normally.

Set the optional staging secret `PPT_AGENT_PERSONAL_PASSWORD` before the evaluation. Use at least 16 characters, different from the participant, admin and operator credentials. After the operator closes the comparison, its response reports `personalTrial.available` and, when available, the UTC claim deadline. Eligibility requires enough of the original 36 calls and USD 3 to reserve another planning call. An unanswered claim expires in two hours.

The owner enters the personal password in the Teams login form to open one fresh private conversation. The session can use up to four model-assisted turns during the next 45 minutes. The original run, release, ledger and spending limits carry over, while the owner receives a distinct request-cache scope. New chat retains the existing turn count and expiry. The owner can preview, restyle and export a completed plan after using the last turn. Signing out ends the personal entitlement. A lost session, ledger or server process prevents a second claim. Keep the staging session available until the owner finishes testing, including during the claim window on a Free service.

The [controlled demonstration runbook](CONTROLLED_DEMONSTRATION.md#operating-the-review-candidate) covers the audience setting, private permission records and offline model. For the native candidate, use the [separate staging proposal and rollback procedure](LEADERSHIP_READINESS.md#pre-release-and-rollback). The deployment branch still runs the original Node service described below.

The leadership demonstration is hosted at [amr-studio-demo.onrender.com](https://amr-studio-demo.onrender.com/). The [Blueprint](../render.yaml) and the Render service record identify `render-leadership-demo` as the deployment branch. On 30 November 2026, Render reported commit [1342671da793](https://github.com/ManlingXu/fao-amr-pptx-builder/commit/1342671da793a5d87496c1f45bb8286d12722c41) live. Recheck the live commit and database expiry for each release.

| Setting | Recorded configuration |
|---|---|
| Web service | One free Node instance in Frankfurt. Root `deploy/render`, Node 24, `npm ci` at build, `npm start` at start, automatic deployment off. |
| Data service | Free PostgreSQL 18 ledger in Frankfurt. The audit recorded expiry **29 December 2026, 22:51 China Standard Time**. The renewal, migration and recovery owner is pending. |
| User routes | `/` serves the Teams-style demo. `/library/` serves checked-source search and export. `/studio` redirects to chat in the public package. The local developer interface is documented in the [local Studio guide](studio/DEVELOPER.md). |
| Health | `/healthz` is process liveness. `/api/live/status` reports configured key/DB availability and can perform migrations, cookie issuance and replay cleanup. It is neither read-only nor proof of a successful inference. |

## Build inputs

- `npm ci` installs locked dependencies and runs the template preparation script. It fetches the NSA presentation if needed and checks the expected size and SHA-256. `npm start` runs the worker build before starting the HTTP server. It requires Python 3 for library page generation; the build uses `PYTHON` or `python3`. [Package scripts](../deploy/render/package.json) · [Template preparation](../deploy/render/scripts/prepare-template.mjs) · [Build](../deploy/render/build.mjs)
- The Studio build also requires a matching private original-page package. It reads `PPT_PRIVATE_CORPUS_FILE` or the loader's local default. If the file is absent, the loader supports an authorized transfer using `PPT_CORPUS_BUILD_TOKEN`. The pack bytes, their access owner and recovery procedure are separate from the public repo. A clean checkout alone cannot build the complete host. [Loader](../deploy/render/vendor/studio/scripts/private-originals.mjs) · [Pinned metadata](../deploy/render/vendor/studio/src/originals/pack-meta.json)
- Server-side configuration includes `DATABASE_URL` for the ledger, `OPENAI_API_KEY` and `OPENAI_MODEL` for live inference, and `LIVE_STATE_SECRET` for signing/replay state. `LIVE_BUDGET_GRANT` identifies the request namespace. The default cooldown is two seconds. A grant name does not impose a spending allowance. Keep live testing within the existing authorized budget. The numerical budget and credential custodians are pending documentation. [Request router](../deploy/render/vendor/studio/src/router.mjs)

## Review, rehearsal and recovery

1. Prepare changes on a review branch. Compare the proposed files to `render-leadership-demo`. A draft PR is a review artifact. A production release is a separate authorized operation.
2. For a staging rehearsal, record the candidate SHA, last working SHA, Node/Python versions, lockfile, private-pack digest, NSA template digest and access owner. Obtain private inputs through their authorized channel. Use test credentials or an offline provider and a disposable database. Follow the [test guide](TESTING_GUIDE.md).
3. Verify a clean build and a second startup using the actual startup command. Exercise `/healthz`, `/library/`, offline chat, module loading and a reopenable deck. Exercise replay against staging PostgreSQL before accepting a ledger change. Record any unavailable inputs or skipped coverage.
4. For an approved release, record the previous deploy, candidate commit, schema/migration compatibility and usable recovery point. If release verification fails, the operator can select a prior successful Render deploy only after checking that its assets and database schema remain compatible. Verify fallback and source-linked export again and record the result. A rollback rehearsal is still open.
5. Track free database expiry and the responsible operator. Free web services can sleep after inactivity and the free database has no managed backups. Any hosting, spend or plan change needs the owner's decision under the [provisional governance record](DECISIONS.md). [Render free-service limits](https://render.com/docs/free)

For the future Python/Graph service, use the [CSI host deployment guide](../deploy/README.md) and [tenant handoff](CSI_HANDOFF_EN.md). Those procedures use separate storage, identity and hosting assumptions.

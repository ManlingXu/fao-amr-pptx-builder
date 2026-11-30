# Deployment and operator handover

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

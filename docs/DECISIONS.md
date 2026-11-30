# Decisions and approvals

The native prototype retains the reusable backend and an offline Teams interface. Publisher-level grants are edition-scoped evidence; organizational corpus and template approval remains outstanding. The current Render plan and development budget remain in force. [Release decision and pending authorizations](LEADERSHIP_READINESS.md)

These are working decisions for this prototype, supplied for the 30 November 2026 handover. They establish a development baseline. Formal FAO approval, procurement, licensing, security review and tenant grants require their respective decision makers.

| ID and status | Working decision | Consequence and revisit point |
|---|---|---|
| D1 · Provisional | Retain the existing backend while evaluating Teams/Copilot options. | Maintain the hosted Node demo and the existing Python connector implementation according to their current contracts. No backend replacement or canonical tenant backend has been selected. Revisit after mapping identity, attachment, source-proof, export and hosting requirements in a Dev tenant. |
| D2 · Provisional | Continue using the pinned demo corpus and template set. Formal corpus and template approval responsibilities are pending. | Preserve checksums, source credits and known exclusions. Refer additions, changes of rights, changed publisher editions and institutional branding to the responsible humans once identified. A technical hash check establishes file identity; institutional approval requires an accountable owner. |
| D3 · Provisional | Retain the current Render demonstration and existing development budget constraints. | Use the public fixtures and no-model tests by default. The numerical spend ceiling, budget owner and database continuity plan are open. Widening public usage, upgrading services or funding paid evaluation requires a distinct decision. |
| D4 · Provisional | Treat Microsoft integration as a potential future FAO pilot. | Assume no enterprise permissions, production approval, licenses or access to FAO data. Use the tenant checklist when an authorized sponsor and environment are available. |
| D5 · Recorded implementation choice | Keep developer authoring/configuration out of the public leadership demo. | The hosted `/studio` redirect is intentional. Local Studio remains the developer-facing reference. Reconsider a hosted view only with an explicit audience, access policy and product decision. [Implementation commit](https://github.com/ManlingXu/fao-amr-pptx-builder/commit/27dc56c117c5) |

## Questions for human decision

| Question | Dependency and evidence needed |
|---|---|
| Who owns product scope and the leadership demo? Which of original-slide reuse, reconstructed briefings and mandatory pre-export approval does a pilot require? | Product sponsor and intended pilot users need to agree on the workflow before choosing a canonical integration backend. |
| Who approves sources, derivative summaries, figures, exclusions, editions, languages and NSA/custom branding? | Identify content/rights and template owners, the review record, a refresh cadence and disposition when a publisher digest changes. |
| Who holds the authorized private pack and template recovery assets? Who can release or roll back the service? | Identify a custodian and operator and record the authorized access channel, version digests and recovery rehearsal without secret values. |
| What live allowance, intended audience and concurrency are funded? Who will handle the database deadline? | Confirm the existing budget, incident contact, maintenance responsibility and a continuity decision. [Deployment](DEPLOYMENT.md) |
| What counts as adequate evidence and a usable multilingual deck? | An AMR reviewer and target-language reviewers should select held-out briefs, minimum quality thresholds, Office versions, fonts and representative test templates. |
| Which tenant, identity, SharePoint locations, attachment path and retention policy can be approved? | A designated tenant/CSI owner must establish permissions, licensing, sharing rules, data policy and real-user acceptance. [CSI handoff](CSI_HANDOFF_EN.md) |

When a decision changes, record the date, scope, named decision maker or formal reference, and which prior entry it supersedes. Update the affected [requirements](PRODUCT_REQUIREMENTS.md) or [roadmap](ROADMAP.md) in the same review.

# Working on the AMR PowerPoint Builder

Read [project context](docs/PROJECT_CONTEXT.md) to identify the runtime you are changing. Read the corresponding [requirements](docs/PRODUCT_REQUIREMENTS.md), [open issues](docs/KNOWN_ISSUES.md) and [test guide](docs/TESTING_GUIDE.md). The public Render service demonstrates a possible FAO pilot. Organizational authority, funding and tenant access are recorded in the [decision log](docs/DECISIONS.md).

For current Teams work, read the [leadership release gates](docs/LEADERSHIP_READINESS.md) and the [edition-specific rights review](docs/PUBLISHER_RIGHTS_REVIEW.md). Run offline by default. Using the owner’s OpenAI API key or credits requires explicit approval for that bounded evaluation.

## Protect the evidence

- Keep the original source ID, edition or digest, original page number and publisher link attached through retrieval, drafting, reordering, translation, preview, restyling and export. Distinguish output slide position from original page number. Preserve primary and supporting references for deliberate comparisons.
- Use checked summaries or supported passages from verified originals for factual claims. Catalogue labels, search scores and unreviewed OCR can help find a page. Check quantities against the actual chart series, panel, axis, units, population and reporting period. Decline or identify a gap when the available evidence cannot answer the brief.
- Prefer distinct primary pages for newly authored slides. Preserve the user's specified scope on resize or revision. Never pad a deck to meet the slide count or silently replace its source edition. Keep corpus manifests, figure credits and licence records tied to the reviewed version.

## Make and verify changes

- Trace the real entry point before editing. Render runs `deploy/render/`, local Studio uses `studio/` and Python, and the Microsoft connector calls FastAPI. These paths share concepts and have different contracts. Check which vendored or generated copy the shipping build reads.
- Keep changes scoped, reuse the owning module, and preserve saved drafts, API contracts and previous versions when compatible. For state-changing requests consider duplicate delivery, interrupted work, access scope and recovery.
- Reproduce a defect on its affected path, then add or run the smallest regression check that covers it. Test through the host adapter for routing, through the exported PPTX for provenance and editability, and through the preview for UX changes. Report passes, failures and skips with the revision, runtime and fixture.
- Exercise non-English briefs and follow-ups when touching language, layout or intent. For Arabic, inspect paragraph direction, mixed Arabic/Latin text, numerical values, units, links and notes in the actual PPTX and rendered preview. Disclose which renderers were tested.

## Protect budget, credentials and releases

- Default to the offline path, public fixtures and injected model replies for development and CI. Establish the authorized budget and purpose before a paid test. Reuse request IDs for retries and signed drafts for unchanged exports. Never assume the cooldown is a spending limit.
- Keep credentials, connection strings, build-transfer tokens, private corpora and uploaded templates out of Git, PRs, logs and screenshots. Document variable names and approved access procedures. Use synthetic users and templates for shared tests.
- Work on a review branch. Keep production deployment, service changes and paid validation separate from routine implementation, PR review and documentation work. Confirm the approved release target and rollback procedure before any authorized deployment. [Deployment guide](docs/DEPLOYMENT.md)
- Update the owning handover document in the same review as a material product, architecture, inventory, cost, deployment or test change. Record the revision/date and evidence behind a status change. Update history for milestones and decisions for policy changes. Link to existing procedures instead of copying them.

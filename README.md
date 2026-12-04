# AMR PowerPoint Builder

Teams Mode opens a private guest workspace at the original Render URL and helps presenters select and assemble complete, editable slides from public antimicrobial resistance presentations. Its search index covers 4,621 verified original slides across 179 presentations. A future FAO Teams and Copilot Studio pilot requires organizational approval and tenant access. [Integrated Teams agent and current release](docs/INTEGRATED_TEAMS_AGENT.md) · [Earlier leadership rehearsal](docs/LEADERSHIP_READINESS.md)

The [public website release record](docs/PUBLIC_LEADERSHIP_RELEASE.md) covers the original hostname, automatic browser access, public slide permissions, the persistent budget and the recovery point.

The [earlier Teams browser acceptance record](docs/TEAMS_BROWSER_ACCEPTANCE.md) covers the programme-director deck, source drawer, multilingual and template checks, and owner browser access.

The [hosted leadership evaluation](docs/LEADERSHIP_PHASE_ACCEPTANCE.md) records the earlier candidate’s evidence coverage, model usage, template checks and release decision.

**[Open the Render demo](https://amr-studio-demo.onrender.com/)** · [Browse the public Evidence Library](https://amr-studio-demo.onrender.com/library/) · [Project context and verified inventory](docs/PROJECT_CONTEXT.md) · [Instructions for contributors and agents](AGENTS.md)

**中文：** Render 领导层演示提供 Teams 风格的对话体验，可从公共 AMR 课件检索证据并导出带原始页码的可编辑简报。FAO 的 Teams/Copilot Studio 试点仍需组织审批和租户验证。[中文入门](docs/START_HERE_CN.md) · [中文 V2 流程](docs/V2_WORKFLOW_CN.md)

## Choose a workflow

| Workflow | Entry point |
|---|---|
| Hosted leadership demo and public export | Teams-style chat at `/` and public source search/export at `/library/`. See [known issues](docs/KNOWN_ISSUES.md) for the offline chat fallback and [deployment](docs/DEPLOYMENT.md) for operating dependencies. |
| Local Studio and developer configuration | Run `start-studio.cmd` on Windows or `./start-studio.sh` on macOS/Linux, then open `http://127.0.0.1:8768/`. Python 3.11+ is required. [Studio installation and developer guides](docs/studio/README.md) |
| Python backend and Microsoft integration | Start with the [local API guide](docs/START_HERE_EN.md), [V2 storyline workflow](docs/V2_WORKFLOW_EN.md), [Copilot setup](docs/COPILOT_STUDIO_EN.md) and [CSI handoff](docs/CSI_HANDOFF_EN.md). Tenant configuration and acceptance are separate work. |

For local original-slide search, prepare the AMR corpus after the first local launch and relaunch Studio. The launcher and source links may resolve different numbers of available originals over time. [Local installation](docs/studio/USER_INSTALLATION.md) · [Current corpus baseline](docs/PROJECT_CONTEXT.md#inventory-at-the-audited-release)

## 本地 AMR 演示工作台

在 Windows 解压最新版仓库，双击 `start-amr.cmd`。首次启动按 184 份正式目录准备本地资料，复用能通过校验的旧课件，再打开 <http://127.0.0.1:8765>。实际可用数取决于发布方下载情况。新版首页用对话完成选页与导出。输入主题和页数，助手会先给出逐页方案。你可以追问来源或要求调整，确认后下载可编辑初稿，再上传自己的 PPTX 或 POTX 模板。

[全库对话录屏指南与可复制台词](docs/RECORD_LOCAL_DEMO_CN.md) · [历史七份课件练习](docs/LOCAL_AMR_DEMO_CN.md) · [正式目录及来源分布](examples/public_corpus/amr/SOURCES_CN.md)

选页使用本地逐页索引，检索标题、正文、备注，以及与国家、物种和专题相关的线索。选择 Ollama 时，本机模型从候选页中挑选证据。PowerPoint 备注与 `source_map.json` 记录原文件、页码和发布者链接。统一编排模式可以把证据重新排成简报页。证据不足时，界面显示缺少的页数。每次生成会创建独立的输出文件夹。

## Python backend and intended Copilot workflow

1. **Understand:** Copilot Studio supplies the conversational LLM and collects the request.
2. **Expand, search and rerank:** Copilot can generate complementary lexical queries. The backend returns real source pages; a grounded prompt may rerank only those candidates and must preserve copied evidence and gaps.
3. **Plan and revise:** the backend saves a revisioned storyline with exact candidate slide IDs. Follow-up requests can reorder sections and selected slides without losing source provenance.
4. **Analyze and design:** Python reports observable page structure. Copilot may choose only among layout names returned by the uploaded template; Python validates and applies those choices.
5. **Confirm and assemble:** the user approves the exact current plan revision, slides, order and template treatment. The backend rechecks sources and produces an editable draft.
6. **Check and deliver:** a heuristic report flags off-canvas objects, substantive overlaps and very dense text. Copilot returns only the completed authenticated link, warnings and source map.

The [V2 plan workflow](docs/V2_WORKFLOW_EN.md) adds four versioned planning tools (Create/Read/Revise/Finalize), with real-user authentication and current-revision checks. The [V3 Copilot setup](docs/COPILOT_STUDIO_EN.md#v3-configure-the-ai-decision-prompts) adds four manual prompt blueprints plus `AnalyzeSlides`, validated per-slide layout overrides and `GetLayoutReport`. Backend processing is implemented; the prompts, connector, chat attachment path and Teams publication still require tenant configuration and validation. Original direct formatting is retained, so this remains constrained template application rather than arbitrary generative redesign.

The local workbench supports topic-based drafting with a deterministic index or an installed Ollama model. The Copilot tools described above use separate tenant configuration. Both routes use evidence from source slides.

## Try the 184-deck AMR collection

The catalogue contains 4,708 original slides on antimicrobial use, resistance and stewardship. Animal and One Health together cover 95 presentations. In the November 2026 replay, 183 of 184 files (4,697 slides) downloaded and verified. Each entry lists a representative original slide, publisher and pinned file hash. Discovery checks seven institutional source collections. Candidates require content and provenance review before inclusion. Another 169 distinct, parseable candidate files (3,143 pages) have a [separate pinned download list](examples/public_corpus/amr/candidate-fetch.csv) for content review.

[31 个来源网站与课件数量](examples/public_corpus/amr/SOURCES_CN.md) · [选页逻辑与 AI 的作用](docs/AMR_SELECTION_LOGIC_CN.md) · [AMR 专题演示与下载步骤](examples/public_corpus/amr/README.md) · [Browse the verified AMR catalogue](examples/public_corpus/amr/catalog.csv)

### Run the 10-slide template showcase

After downloading the AMR corpus, create three editable versions of the same ten-slide Zambia presentation:

```powershell
.\.venv\Scripts\python.exe scripts\run_amr_ten_slide_showcase.py --corpus-dir .local\amr --output-dir build\amr-ten-slide-showcase
```

Open `AMR_10_Slide_Original.pptx`, `AMR_10_Slide_Blue.pptx` and `AMR_10_Slide_Green.pptx` in that order to compare the original design with two template treatments. The script verifies that slide order, provenance, substantive text and notes remain aligned. Pass `--template-a` and `--template-b` to use two local PPTX/POTX templates instead of the generated demonstration templates.

This deterministic local showcase demonstrates ten-slide assembly, structural analysis, template application and provenance preservation. It does not call an LLM or Microsoft service and does not represent Copilot's grounded reranking or layout decisions.

## Try the 120-deck public demo

[中文演示与运行步骤 · Public corpus walkthrough](examples/public_corpus/README.md) · [Download the example PowerPoint with credits](examples/public_corpus/Vietnam_AMR_demo.zip) · [Browse the 120 sources](examples/public_corpus/catalog.csv)

The optional public corpus contains 2,322 slides across 120 verified presentations on AMR, One Health, food safety and livestock. Search the full corpus, review source pages and related versions, choose individual slides and confirm an editable draft. A worked example selects three original slides from two presentations for a briefing on Vietnam. The four synthetic decks below provide a quick offline check.

## Try locally

Use Python 3.11 or later. From the repository root on macOS/Linux:

```bash
python -m venv .venv
.venv/bin/python -m pip install -e ".[test]"
.venv/bin/python -m pytest
.venv/bin/python scripts/run_demo.py
.venv/bin/python scripts/run_template_demo.py
```

On Windows, substitute `.venv/Scripts/python.exe` for `.venv/bin/python`. The V1 demo saves a three-slide draft and provenance in `examples/output/`. The V2 demo saves a revised storyline, source map and editable draft in `examples/output/v2/`. It calls no Microsoft service or model. The four source fixtures in `data/presentations/` are synthetic.

For the local API, run `start-local.cmd` on Windows or `bash start-local.sh` on macOS/Linux, then open <http://127.0.0.1:8000/docs>.

## Configure the twelve Python connector tools

| Copilot tool | Purpose |
|---|---|
| `SearchSlides` | Find candidates with source and date evidence |
| `GetSlideVersions` | Review related source versions |
| `PlanPresentation` | Propose a section-by-section storyline grounded in approved slides |
| `GetPresentationPlan` | Read the current saved plan and revision |
| `RevisePresentationPlan` | Change section order and selected slides; reject stale revisions |
| `CreateDraftFromPlan` | Create only after approval of the exact current plan |
| `UploadTemplate` | Receive the uploaded PPTX/POTX file as bytes and return a private template ID |
| `CreateDraft` | Submit explicitly confirmed, ordered slide IDs and an optional template ID |
| `ApplyTemplate` | Apply an uploaded template to an owned completed draft, creating a new file |
| `GetDraftStatus` | Retrieve progress and the completed result |
| `AnalyzeSlides` | Inspect selected pages structurally before making a layout decision |
| `GetLayoutReport` | Review heuristic layout risks in a completed output |

The proposed organizational setup uses Entra user authentication and a separately authorized Graph service identity. The API-key definition is for a local or controlled pilot. `flow-design.json` is a configuration blueprint, not an importable agent or solution. Follow the [Chinese](docs/COPILOT_STUDIO_CN.md) or [English](docs/COPILOT_STUDIO_EN.md) setup guide.

**V3 is backend code plus Copilot prompt/topic blueprints, not an already-published Teams agent.** The LLM plans, expands queries, reranks and chooses allowed layouts only after the four prompt actions have been configured in Copilot Studio. The local demos remain deterministic and do not call a model.

## Operating boundary for the Python pilot design

The pilot design requires one approved source library whose entire contents are accessible to the same authorized audience. App-only Graph indexing does not apply each user's individual SharePoint file permissions. Entra scopes API job access to the requester; saved output files follow the destination folder's SharePoint permissions. API-key users share one identity.

Run one service process on one instance with persistent storage. Dates and version grouping contain heuristics; supported native slides retain their formatting, but representative files still need final PowerPoint checks. See [acceptance](docs/ACCEPTANCE.md) and [verification](docs/VERIFICATION.md).

Template uploads are private to the authenticated requester and excluded from the search index. The backend accepts macro-free PPTX/POTX files up to 16 MiB; chat channels can impose smaller limits or restrict these file types. Templates must define their branding in slide masters/layouts; sample slides are excluded from output. Files whose visual design exists only on sample slides need the design moved into the master/layout first.

Live tenant OAuth, Graph grants, hosting, connector import and Teams publication require CSI configuration and validation. Use [`.env.production.example`](.env.production.example), the [CSI handoff](docs/CSI_HANDOFF_EN.md) and [deployment guide](deploy/README.md).

## Repository map

| Path | Contents |
|---|---|
| `deploy/render/`, `render.yaml` | Hosted Studio, Evidence Library, runtime adapter and Render Blueprint |
| `presentation_search/` | Search, dates, identity, structural analysis, jobs, layout checks, original-slide assembly and SharePoint provider |
| `integrations/copilot-studio/` | Two connector templates, agent instructions, workflow and four AI prompt blueprints |
| `scripts/`, `deploy/` | Local run, connector export, packaging and host setup |
| `data/presentations/`, `examples/output/` | Synthetic sources and demo result |
| `examples/public_corpus/` | Verified public download catalogue, walkthrough and worked PowerPoint example |
| `docs/`, `tests/` | Bilingual setup, acceptance and focused regression tests |
| `.github/workflows/tests.yml` | Python workflow and local launcher checks |

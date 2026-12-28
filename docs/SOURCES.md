# Source references

Reviewed for the core setup guide on 18 November 2026. These are official platform references; CSI validates current tenant UI, policy and organizational terms.

| Topic | Official reference |
|---|---|
| Direct connector setup | [Use connectors in Copilot Studio](https://learn.microsoft.com/en-us/microsoft-copilot-studio/advanced-connectors) |
| Tool identity and explicit confirmation controls | [Add tools to custom agents](https://learn.microsoft.com/en-us/microsoft-copilot-studio/add-tools-custom-agent) |
| OAuth endpoints, scopes, redirect and refresh configuration | [Verify custom-connector OAuth](https://learn.microsoft.com/en-us/troubleshoot/power-platform/power-automate/connections/verify-oauth-configuration) |
| Graph resource-scoped permissions | [Selected permissions](https://learn.microsoft.com/en-us/graph/permissions-selected-overview) |
| Teams access and publication | [Teams channel publication](https://learn.microsoft.com/en-us/microsoft-copilot-studio/publication-add-bot-to-microsoft-teams) |
| Custom upload versus installation-link/catalog distribution | [Teams custom-app settings](https://learn.microsoft.com/en-us/microsoftteams/teams-custom-app-policies-and-settings) |
| Applicable licensing and capacity | [Copilot Studio licensing](https://learn.microsoft.com/en-us/microsoft-copilot-studio/billing-licensing) |
| Author access and publication errors | [Publication-license troubleshooting](https://learn.microsoft.com/en-us/troubleshoot/power-platform/copilot-studio/licensing/publish-license-error) |
| Existing Python App Service hosting | [Python App Service configuration](https://learn.microsoft.com/en-us/azure/app-service/configure-language-python) |
| Source ZIP deployment | [Azure ZIP deployment](https://learn.microsoft.com/en-us/azure/app-service/deploy-zip) |

Search ranking, date inference, source checks and slide assembly are custom implementation behavior. Their evidence is the source code, tests, synthetic examples and [acceptance checks](ACCEPTANCE.md), not Microsoft feature guarantees. Synthetic presentation text is not official FAO evidence.

### Public AMR source review, 14 December 2026

| Edition and official source | Page, asset and reuse status |
|---|---|
| [EMA ESUAvet annual report for 2025](https://www.ema.europa.eu/en/documents/report/european-sales-use-antimicrobials-veterinary-medicine-annual-surveillance-report-2025_en.pdf), published 7 December 2026, EMA/264865/2026, 125 pages. SHA-256 `17ac9e364764d1abb0fec7832087070ce463f778b2c8a954a942905a0ca85f65`. | P. 18 Fig. 4 compares sales by AMEG category with animal biomass. P. 31 Fig. 18 compares reported use across four species with sales for all food-producing animals. Retain the reporting-coverage footnote. P. 2 permits reproduction with attribution and excepts third-party assets. Both charts are candidates for attributed extracts. The stock cover photos are excluded. No export permission or PDF ingestion was added. |
| [VMD UK-VARSS 2024](https://www.gov.uk/government/publications/veterinary-antimicrobial-resistance-and-sales-surveillance-2024), corrected 2 February 2026. PPTX matches catalogue SHA-256 `d8417173c7ce257a5d24710c69570f045bba650ddf4a0fe93f352bb3fc033090`. | Original slide 8, salmon row, reports 8.1 mg/kg for 2024. The correction notice confirms 1.6 tonnes. The slide points to report section 2.3.5.1. Compare the embedded figure and its left-hand species label when checking the reading note. Existing public original-page reuse is permitted under the project's OGL v3 decision for this edition and page. |
| [Quadripartite second biennial implementation report](https://www.who.int/publications/b/82171), 2026, ISBN 9789240119901. | Policy source covering 2022–2024. WHO specifies CC BY-NC-SA 3.0 IGO. Figure ownership and page-level screening remain open. Catalogue candidate only. |
| [EMA Antimicrobial Sales and Use Platform video guides](https://www.ema.europa.eu/en/veterinary-regulatory-overview/antimicrobial-resistance-veterinary-medicine/antimicrobial-sales-use-platform), checked 14 December. | Five training videos, including dataset submission (3) and template download/upload (4–5). No stable PPT page or dated edition established. Link only pending separate rights review for video stills. |

The branch at `4874c90` passed 60 offline Python checks for editions, revisions, distinct original pages, picture and source preservation, preview versions and template exports, plus 10 Node routing checks. The public readiness URL initially returned 503 and succeeded on a separate retry along with the home and 2024 source pages. This run made no production chat requests.

### Public AMR source review, 21 December 2026

| Edition and official source | Page, asset and reuse status |
|---|---|
| [JIACRA V](https://www.efsa.europa.eu/en/news/multi-agency-report-emphasises-need-sustained-action-antimicrobial-use-tackle-resistance), ECDC, EFSA and EMA, 15 December 2026. Surveillance edition 2022–2024. | Main report p. 11 Fig. 1 depicts the associations examined. P. 15 Fig. 2 shows country indicators over 2015–2024. This longer range is specific to the trend figure. The report states CC Attribution-NoDerivs. Retain the original attribution, legend and footnotes. Link to the publisher pending asset review before copying any figure or restyling it. |
| [JIACRA V simplified summary](https://www.ema.europa.eu/en/documents/report/simplified-document-ema-ecdc-efsa-fifth-joint-inter-agency-report-integrated-analysis-antimicrobial-agent-consumption-occurrence-antimicrobial-resistance-bacteria-humans-food-producing-animals-eu-eea_en.pdf), December 2026 | Accessible briefing and training resource. Its p. 2 Fig. 2 illustrates the sectors and associations. Its figure numbering differs from the main report. P. 5 credits EFSA. Link only pending its own reuse review. |
| [UK-VARSS 2023](https://www.gov.uk/government/publications/veterinary-antimicrobial-resistance-and-sales-surveillance-2023), first published 19 November 2024, publisher updates through 31 July 2026 | Official 18-slide PPTX still matches the catalogue digest. Original pp. 6–7 contain separate sector tables. For instance, gamebird use is reported in tonnes on p. 6, laying-hen use in daily doses per 100 bird-days on p. 7. Both have an existing OGL v3 public-page reuse decision. All 18 original page anchors were present on the demo. |
| [WOAH announcement of the independent AMR evidence panel](https://www.woah.org/en/new-independent-scientific-panel-to-inform-global-response-to-antimicrobial-resistance-threat/), 7 December 2026 | Policy background. Web article without fixed page numbers. No photo reuse clearance established. |

At branch revision `4874c90`, 49 offline Python and 10 Node checks passed. A separate local HTTP replay used a cover and UK-VARSS 2023 originals 3, 6, 7 and 8. The full preview contained five slides. Reopening original, uploaded and NSA template exports confirmed five positions, distinct original pages, the same source digest, and unchanged embedded table images for pp. 6–7. The public home, readiness and source page returned 200 after initial timeouts. No production chat requests or model inference were used.

### Public AMR source review, 28 December 2026

| Edition and official source | Page, asset and reuse status |
|---|---|
| [WOAH ANIMUSE global report, analysis of 2024 data](https://www.woah.org/app/uploads/2026/11/animuseglobalreporten.pdf), 2026 release | Printed p. 8 Fig. 1 maps reporting participation. Printed p. 9 Fig. 2 plots numbers of participants across collection rounds. Neither measures the quantity used. Data were extracted in April 2026. CC BY-SA 3.0 IGO, with citation and share-alike requirements for adaptations. WOAH excludes logo use. Candidate charts only, pending individual asset and export-credit review. |
| [WOAH AMR Working Group meeting report](https://www.woah.org/app/uploads/2026/12/202612-amrwg-report-oct-26-v2.pdf), English v2, meeting held 27–29 October 2026 | P. 9 discusses the new species-level ANIMUSE reporting option and a possible move to biennial publication. A future cadence was discussed, not established. Policy citation only. No figure-level rights decision. |
| [WOAH training webinar series](https://www.woah.org/fr/evenement/des-animaux-en-bonne-sante-des-antimicrobiens-preserves/), 18–24 November 2026 | The 18 November agenda covers field-level and species-level reporting. Public event page, no stable slide numbers. Slide, recording and still-image permissions unverified. |
| [UK-VARSS 2021](https://www.gov.uk/government/publications/veterinary-antimicrobial-resistance-and-sales-surveillance-2021), 8 November 2022 | Official 19-slide PPTX still matches catalogue digest `db3f0249d0cab39486b92631d91a72243bbca990ae1c851ac630842f0ad99c6d`. Original p. 8 is the all-species sales total in tonnes (report p. 7). Original p. 9 contains the food-animal harmonised indicators (report p. 27, Fig. 1.12). Existing public-page decisions allow both under OGL v3 subject to exceptions. |

The branch at `4874c90` passed 66 offline Python and 10 Node checks. With UK-VARSS 2021 pages 8 and 9 pinned, the HTTP preview contained a cover and two distinct originals. Original and uploaded custom designs both reopened with the same page order and edition digest, identical original page-8 image bytes, and the same embedded page-9 chart workbook. The public readiness URL returned 503 and several public GETs timed out during the initial checks. No production model or chat requests were made.

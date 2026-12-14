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

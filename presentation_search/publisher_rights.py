"""Published terms verified against particular editions of the public catalogue.

Only the exact edition and the original catalogue notice may match. Notes describe
the evidence and openly licensed components; they are not operator approvals.
"""
from dataclasses import dataclass, field


CHECKED = "2026-12-01"
CC_BY = "https://creativecommons.org/licenses/by/4.0/"
ILRI_TERMS = "https://www.ilri.org/rights-and-permissions"
EC_TERMS = "https://commission.europa.eu/legal-notice_en"
EC_LOGO = "https://commission.europa.eu/document/download/2714841e-1292-447c-a852-db53fa2527b9_en?filename=2025_Guidelines_for_partners.pdf"
EU_FLAG = "https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:42012Y0908(01)"
UBA_TERMS = "https://www.umweltbundesamt.de/sites/default/files/medien/1410/publikationen/2018-12-19_texte_115-2018_tam-kommunikation-abschlussbericht.pdf"
EBUG_TERMS = "https://www.e-bug.eu/legal-information"


@dataclass(frozen=True)
class EditionTerms:
    status: str
    license_url: str
    notice: str
    evidence: tuple
    scope: str
    page_count: int
    exclusions: dict = field(default_factory=dict)
    original_notice: str = ""


EDITION_TERMS = {
    ("amr-assessing-antimicrobial-resistance-and-antibiotic-use-in-agr-3f814048",
     "3f8140480bf9f7b16e07b964ba6f815b79e772c9e3da62c76d726c883958f17a"): EditionTerms(
        "cc-by-4.0", CC_BY,
        "The displayed final ILRI layout licenses this presentation under CC BY 4.0. Credit the named authors, ILRI and the source edition, link the licence, and identify adaptations.",
        ("https://cgspace.cgiar.org/items/f9e719bb-c34a-4474-a5f3-415106353df9", ILRI_TERMS,
         "PPTX slide 17 uses ppt/slideLayouts/slideLayout46.xml"), "whole-slide-except-separate-rights", 17,
        {5:"separately-credited-consultancy-figure", 8:"separately-credited-research-figure",
         9:"journal-page-reproduction", 10:"journal-page-reproductions",
         13:"partner-branding-and-graphics", 14:"partner-branding-and-graphics", 15:"partner-branding-and-graphics"}),
    ("amr-cgiar-strategy-on-antimicrobial-resistance-ilri-s-position-o-608d9d72",
     "608d9d72312a08f2991647f71300738fab84a4449176081020b7badf9240296a"): EditionTerms(
        "cc-by-4.0", CC_BY,
        "The displayed final ILRI layout licenses this presentation under CC BY 4.0. Credit the named authors, ILRI and the source edition, link the licence, and identify adaptations.",
        ("https://cgspace.cgiar.org/items/6755316c-becf-4afc-a3aa-059bfd9d7ded", ILRI_TERMS,
         "PPTX slide 14 uses ppt/slideLayouts/slideLayout32.xml"), "whole-slide-except-separate-rights", 14),
    ("ec-amr-teaching-materials", "39eff55c00be0fab47dea123b0e35648c0abb16fe9c7b59b3e319806ff8982d0"): EditionTerms(
        "cc-by-4.0", CC_BY,
        "European Commission, DG SANTE. Commission-owned content is CC BY 4.0 unless otherwise stated. Credit the European Union and the source, link the licence and identify changes. Preserve the source emblem in context and avoid implying EU endorsement or a new institutional connection.",
        ("https://health.ec.europa.eu/home-antimicrobial-resistance-campaign/resources-antimicrobial-resistance-campaign_en",
         EC_TERMS, EC_LOGO, EU_FLAG), "commission-owned-content-with-emblem-conditions", 21,
        {1:"campaign-mark", 11:"commission-corporate-logo", 12:"commission-corporate-logo",
         13:"commission-corporate-logo", 17:"identifiable-private-person",
         20:"separately-attributed-quotation", 21:"campaign-mark"},
        "See European Commission legal notice and individual material terms."),
    ("amr-regulation-eu-2019-6-major-tool-for-addressing-amr-a38d7980",
     "a38d798047d8ca31fa8c583fe82845773e6d84a88cd6082968bcb51015bb0325"): EditionTerms(
        "cc-by-4.0", CC_BY,
        "Slide 13 grants CC BY 4.0 for the presentation content and reserves separately owned elements. Every original page inherits the Commission corporate logo. Whole-slide export requires applicable logo permission.",
        ("https://www.amrfvtraining.eu/wp-content/uploads/2024/10/01dg_sante_eng.pptx", EC_TERMS, EC_LOGO),
        "commission-content-with-corporate-logo", 13, dict.fromkeys(range(1,14),"commission-corporate-logo")),
}

# The 2024 bundles are explicitly designed for educators to integrate individual
# pages into teaching materials. The current general export does not assert that purpose.
for _id, _digest, _count, _page in (
    ("amr-minimierung-der-landwirtschaftlichen-eintrage-von-tierarznei-897780de",
     "897780de598d82b6961d3d2c1216cb53fe0c4855a95aea2438010dae6ded7e33", 66,
     "https://www.umweltbundesamt.de/dokument/lehrmaterialien-landwirtschaft-zip"),
    ("amr-umweltaspekte-von-tierarzneimitteln-in-der-tiermedizinischen-7b8738b2",
     "7b8738b2ba13b2c6646f4a00d80064fff2966a436590ed72b96b746aabf53d73", 55,
     "https://www.umweltbundesamt.de/dokument/lehrmaterialien-tiermedizin-zip"),
):
    EDITION_TERMS[_id,_digest] = EditionTerms(
        "purpose-limited", UBA_TERMS,
        "Umweltbundesamt expressly provides for educators to integrate individual slides into existing teaching materials. Establish the instructional use, retain the publisher/source credits and review separate picture rights before release for that use.",
        (_page, UBA_TERMS), "educator-integrating-slides-into-teaching-materials", _count)

for _id, _digest, _count in (
    ("amr-treatment-of-infection-antibiotics-key-stage-2-d3675ae0", "d3675ae0624cc7acd1e0f200883c54f5b8fa5dd5f5f471271d7f884fb0f90230",36),
    ("amr-treatment-of-infection-antibiotic-use-and-antimicrobial-resistan-7b9b7961", "7b9b796111c212801c0f2b462e062f007741a33b9cb84032dc16ee29abdb4b3c",34),
    ("amr-preventing-and-treating-infection-vaccinations-and-the-responsib-f290c446", "f290c4463756cbdc77bf4ab4bc5460a50455e48eeeb91c7896545485b6d37c58",19),
    ("amr-preventing-and-treating-infection-antibiotic-resistance-and-vacc-b7f8eb5c", "b7f8eb5cfc638d1da8d4d7c1dac917fa0a56d03752a31d9f72c0496751b7d2c5",29),
):
    EDITION_TERMS[_id,_digest] = EditionTerms(
        "purpose-limited", "https://creativecommons.org/licenses/by-nc-sa/2.0/uk/",
        "The e-Bug Consortium identifies CC BY-NC-SA 2.0 UK (England and Wales) with exceptions. Establish noncommercial use and share-alike compliance, credit the e-Bug Consortium, and check third-party assets.",
        (EBUG_TERMS,), "noncommercial-share-alike-with-exceptions", _count)


def reviewed_terms(row):
    terms = EDITION_TERMS.get((row.get("id"),row.get("sha256")))
    if terms and (row.get("license") or "").strip() == terms.original_notice:
        return terms
    return None

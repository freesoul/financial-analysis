# Milestone 7.5.6 — Business-model classification repair (WP1)

## Root cause verified

The legacy full-research generator (`invest.company.analysis`) tagged business models from
`_tag_text` over the **entire** evidence pack, including shared macro/condition events and
peer/market excerpts, and then applied first-match keyword rules. Every issuer's evidence pack
contains the shared condition event "US Section 232 automobile and parts tariffs", whose
"automobile" token triggered the `automotive` tag; Micron also matched `shipments`; and the
legacy rule order ranked `{automotive}` (and `{luxury, automotive}`) ahead of semiconductor,
software, media and internet rules. The resulting cached documents carried:

- ASML, NVIDIA (NVD), Meta (FB2A), Micron: `automotive manufacturer` (4 reported issues);
- Amazon (AMZ): `luxury automotive manufacturer with brand-led pricing and controlled volumes`;
- Alphabet, Broadcom, Microsoft: `subscription enterprise cloud software platform`.

The unified `invest analyze` path already recomputes classification (`analysis.classification`),
but the legacy cached documents did not carry canonical archetype fields; the accounting bridge
could fall back to recomputing from the legacy label and tags.

## Generic repair

- **Scoped evidence only.** Legacy `_build_company_section` now derives tags/classification from
  scoped issuer own-business description and revenue-mechanism evidence, excluding shared
  condition events, peer/macro/market boilerplate, accounting-policy/ASU/FASB sentences,
  cybersecurity/privacy compliance, "if we fail…" risk factors and internal software-deployment
  mentions. Operational software does not establish a software provider; software-as-a-product
  requires revenue/subscription/licence/customer-offering evidence.
- **Affirmative automotive/luxury/semiconductor signals.** `shipments` is no longer an automotive
  keyword; automotive requires affirmative vehicle manufacture/sale own-activity evidence; compound
  luxury-automotive requires corroborating signals. Luxury requires affirmative luxury/prestige
  pricing evidence, not generic "premium"/brand/exclusive-distribution wording. Semiconductor
  product/hardware signals (GPU/accelerator/chip/wafer/DRAM/NAND/HBM/flash memory/processors,
  semiconductor products/devices) require own-business context and win over incidental software
  mentions; risk-factor or capital-equipment procurement sentences do not. Equipment suppliers
  (lithography systems sold to chip producers) remain `industrial_equipment`, distinct from
  semiconductor device producers.
- **Specialised operating archetypes.** Restaurant classification requires restaurant/franchise
  operation/revenue evidence (selling syrup or products *to* restaurants is a customer channel,
  not a restaurant business); beverage/food/consumer-staples evidence maps to a branded consumer
  staples business; advertising/user/paid-services/platform evidence repeated across own-business
  evidence maps to an internet advertising and content platform rather than software or
  industrial equipment.
- **Canonical fields and conflict handling.** `research.business_model` now emits
  `canonical_archetype`, `canonical_evidence` and `canonical_conflicts`; `classify_business`
  downgrades an incompatible label to the canonical-derived label or "unclassified business model
  (insufficient evidence)" and records the conflict instead of keeping a confident wrong label.
  `accounting.py` prefers stored canonical fields and refuses to misroute the accounting bridge
  when canonical is absent and label/tags conflict. `reconcile_business_model_classification`
  re-evaluates stored legacy documents from scoped evidence and canonical archetype, and
  production cached-document revalidation (`_revalidated_cached_analysis`) replaces the effective
  label/tags while preserving `stored_classification`/`stored_tags` and recording the conflict.

## Before → after (10 cached full-research documents)

| Issuer | Legacy label (before) | Reconciled label (after) | Canonical archetype | Downstream effect |
|---|---|---|---|---|
| Alphabet (ABEC) | subscription enterprise cloud software platform | internet advertising and content platform business | other on legacy cached evidence (general); software_saas when fuller conversion evidence includes the service description | label corrected; valuation archetype unchanged (operating company) |
| ASML | automotive manufacturer | semiconductor and chip technology business on the fragmentary legacy cache (semiconductor capital equipment supplier when full equipment/lithography evidence is available) | industrial_equipment with full equipment-supplier evidence; unresolved/general on the fragmentary legacy cache | label no longer automotive or chip-foundry; equipment economics kept distinct; valuation unchanged |
| NVIDIA (NVD) | automotive manufacturer | semiconductor and chip technology business | semiconductor_foundry (operating family, general bridge) | label corrected; accounting bridge software → general (corrected routing); profile archetype operating company unchanged |
| Microsoft (MSF) | subscription enterprise cloud software platform | subscription enterprise cloud software platform (unchanged) | software_saas (software bridge) | unchanged |
| Netflix (NFC) | media and content business | media and content business (unchanged) | media_streaming (streaming bridge) | unchanged |
| Amazon (AMZ) | luxury automotive manufacturer with brand-led pricing and controlled volumes | retail and consumer distribution business | other (general bridge) | label corrected; media_streaming regression avoided; retail/cloud evidence governs |
| Broadcom (1YD) | subscription enterprise cloud software platform | semiconductor and chip technology business | semiconductor_foundry (operating family, general bridge) | label corrected; bridge generally consistent (no stored specialized bridge existed) |
| Meta (FB2A) | automotive manufacturer | internet advertising and content platform business | other (general bridge) | label corrected; not industrial equipment or automotive |
| Adobe | subscription-based recurring revenue business | subscription-based recurring revenue business (unchanged; software subscription provider when fuller evidence is present) | software_saas (software bridge) | label retained/refined; bridge unchanged |
| Micron (MU) | automotive manufacturer | semiconductor and chip technology business | semiconductor_foundry (operating family, general bridge) | label corrected; bridge general |

Re-evaluation of all **47 research-eligible issuers** (8/47 stored legacy labels changed): the 10 full-research documents above plus
37 statements-only/missing issuers that have no stored research label/evidence; those remain
explicitly unclassified until analysed rather than receiving a confident fabricated label. No
legacy stored evidence is rewritten in place; the cached documents are reconciled in memory during
production revalidation, and regenerated new analyses emit the new fields directly.

## Affected downstream calculations

- Research valuation/profile archetype remains `operating company` for all 10 cached documents;
  valuation methods/values are not mechanically changed by the label repair. The valuation
  canonical family for `semiconductor_foundry` is `operating`, so NVIDIA/Micron/Broadcom keep
  operating DCF routing.
- Accounting bridge: NVIDIA's legacy software bridge is replaced by general (no software
  adjustment applied to a chip/capex business); all other stored bridges (NFLX streaming,
  ADBE software) are unchanged. Where a legacy label/tags conflict without stored canonical,
  the bridge now becomes unresolved with a reliability limitation rather than routing wrongly.
- Peer selection and economic-profile text consumers now receive the corrected effective label
  and scoped tags (`stored_tags` retained for audit); the old automotive tag no longer leaks into
  the displayed competitive classification.
- For newly analysed companies the ordinary pipeline emits canonical fields and scoped labels
  directly (McDonald's: restaurant and franchise business / consumer_services_restaurant;
  Coca-Cola: branded consumer staples business / consumer_staples in research business model;
  see `m7_5_6_company_research_experiment.md` for any remaining profile-canonical alignment
  caveat found during live conversion).

## Tests and verification

- New `tests/analysis/test_m7_5_6_classification.py` plus `test_m7_5_6_classification_revalidation.py`
  cover shared-condition/tariff false tagging, shipment/automotive affirmative evidence,
  semiconductor hardware vs incidental software vs capital-equipment risk sentences, equipment
  supplier vs foundry, advertising platform evidence, restaurant software-deployment evidence,
  beverage premium ≠ luxury, canonical conflict downgrade, canonical emission, cached-document
  reconciliation in memory without mutating files, and honest unclassified statements-only
  records.
- Required trio `test_classification`, `test_company_intelligence`, `test_m7_5_6_classification`
  and affected accounting/metamorphic/generalization modules pass (95 tests in trio; 201 affected
  modules; full validation recorded in `m7_5_6_acceptance.md`). Known-incorrect classification
  count in the integrated report: **4 → 0**.

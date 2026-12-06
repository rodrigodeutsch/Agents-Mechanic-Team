# Automotive agent team: data sources, tools and anti-hallucination practices

Researched on 2026-12-06. Nothing was installed or called with a paid key. Endpoint details come from each provider's own documentation pages, read on that date; anything not confirmed there is marked as unverified.

## Summary

1. **The main risk is confident invention, not lack of knowledge.** Documented failures of general chatbots on car repair are invented recalls, impossible procedures (for example, replacing lifters "without pulling the head"), wrong fluid specs and EV advice that does not apply (a fuel filter on an electric car). Models tend to sound most certain when they are wrong. Specs (torque, capacities, fluid standards, clearances) are the most dangerous category and must never come from model memory. [findskill.ai summary of Jalopnik, Motor1 and forum tests]
2. **Self-verification without retrieval does not fix this.** Prompt-only "verify yourself" pipelines let the model invent its own evidence and sources; one 2025 paper on such a pipeline even says its own results were fabricated. Verification must re-fetch the cited source, by a separate agent that did not write the claim. [arXiv 2509.05741]
3. **Free, official data covers the Brazilian price and the US recall questions well**: the FIPE table through the free parallelum API, and NHTSA's recall, complaint and VIN decoding APIs. Brazilian recalls, fines and restrictions are only on gov.br-authenticated portals (Senatran), so the agents point the human to them instead of scraping.
4. **Repair data is the gap.** OEM service manuals, TSBs and wiring diagrams sit behind paid services (ALLDATA, Mitchell1) or the manufacturer's site. Without them, the honest answer for a spec is "unknown: check the service manual", and the team must say so.
5. **Adopt ideas and a couple of free APIs, not ready-made "AI mechanic" products.** Small wrappers (a stdlib CLI per API) cost fewer tokens and fewer moving parts than third-party MCP servers, most of which are one-person projects or route through a paid platform.

## Data sources and tools

### Prices (Brazil)

| Source | What it gives | Verdict |
|---|---|---|
| **FIPE table via parallelum API** (`fipe.parallelum.com.br/api/v2`, OpenAPI at deividfortuna.github.io/fipe/v2; MIT) | Brands, models, years, reference price by FIPE code, monthly references, price history. 500 requests/day without a token, 1,000 with a free token (`X-Subscription-Token`). Data updated monthly. A comment on one guide says it moved to `fipe.api.br`, which the Go SDK uses: unverified, so the base URL is configurable. | **Adopt** as `tools/fipe.py` (stdlib, no key needed). |
| What FIPE means | Average of prices actually paid, collected in 24 states, outliers removed, factory version only. It ignores condition, mileage, options and color, and excludes modified, imported, fleet and collector cars. [vrum.com.br, 2026-04] | **Rule in the prompts**: FIPE is a reference, not a fair price. Adjust with listings and condition, and say so. |
| FIPE MCP servers (`mcp-dir/fipe-mcp` via mcp.ai; "Car Price MCP Server"; Apify actors) | Same FIPE data behind a third-party platform login or per-call billing. | **Do not adopt.** Same data, more tokens (13 tools listed in the first), a third party in the path. |
| Classified listings (Webmotors, OLX, iCarros, Mercado Livre) | Current asking prices for the exact version and mileage. No free public API for Webmotors or OLX; the Mercado Livre API and MCP target sellers and need OAuth. | **Use through web search** for 3 to 10 comparable listings, cited by URL and date, labelled as asking prices (tier 2). No scraping. |
| Market indices (Webmotors index, KBB Brasil) | Monthly depreciation trends. | Optional context, tier 2. |
| Parts prices | No official source. Parts makers' catalogs (Bosch, NGK, Cofap, Nakata and others) give part numbers and fitment; marketplaces give prices. | **Web search**, OEM part number first, then 3 or more offers with URLs. Never one price as "the" price. |

### Recalls, history and paperwork

| Source | What it gives | Verdict |
|---|---|---|
| **Senatran portal** (`portalservicos.senatran.serpro.gov.br`, and the Carteira Digital de Trânsito app) | Pending recalls by plate or chassis, plus fines and restrictions. Free, but needs a gov.br login (bronze level or above). | **Point the human to it** with exact steps. The agents never log in for the human. |
| **NHTSA recalls and complaints** (`api.nhtsa.gov/recalls/recallsByVehicle`, `/complaints/complaintsByVehicle`, `/recalls/campaignNumber`) | US recalls and owner complaints by make, model and year. No key shown in the docs. | **Adopt** as `tools/nhtsa.py`, labelled "US market": Brazilian versions often differ, so a US recall is a lead to check in Brazil, not proof. |
| **NHTSA vPIC** (`vpic.nhtsa.dot.gov/api`) | VIN decoding (WMI, make, model year, engine). Strongest for US-market VINs. | **Adopt** in `tools/nhtsa.py vin`. A Brazilian VIN may decode only partly; the human's documents (CRLV) win. |
| IPVA, licensing, transfer | Rates and calendars are set yearly by each state's SEFAZ and DETRAN. | **Web search on the state's own site** (tier 1), with the year. Never a rate from memory. |
| Used-car checks | "Laudo cautelar" (paid inspection report: structure, chassis and engine numbers, auction or salvage history), plus Senatran restrictions. | `buying-inspector` lists them and what each one catches. |

### Diagnosis and repair

| Source | What it gives | Verdict |
|---|---|---|
| DTC structure (SAE J2012 / ISO 15031-6) | The meaning of each character in a code (P/B/C/U, generic or manufacturer, subsystem). The full description text is in a paid standard. | **Adopt** as an offline decoder, `tools/dtc.py`: the structure is fixed, so it is computed, not recalled. Descriptions come from cited sources. |
| OBDb (`github.com/OBDb`, CC BY-SA 4.0) | Community signal definitions per make and model (about 940 repos). | **Not now.** Useful only with a live adapter; share-alike licence. |
| OBD-II MCP servers (`petrpatek/obd2-mcp-server`, MIT, 0 stars; `janspoerer/mcp_obd_ii`) | Read codes, live data and clear codes through an ELM327 adapter. | **Optional, read-only by default**: config entry included, `clear_dtc` denied by the MCP write gate unless the run has `--allow-write`. Young projects: pin a commit before use. |
| OEM owner's manual | Maintenance schedule, fluid specs, capacities, warning lights. Most brands publish it free on their Brazilian site. | **Primary source** for `maintenance-planner` (tier 1). |
| OEM service manual, TSBs, wiring diagrams (ALLDATA, Mitchell1, OEM portals) | Procedures, torque specs, special tools. Paid. | **Not integrated.** Specs with no tier 1 source are reported as unknown. |
| Forums, YouTube | Common failure patterns for a model. | **Tier 3**: allowed as leads, labelled low confidence, never for specs. |

### Safety references

- Jacking: level ground, wheel chocks, the manual's lift points, a rated jack, jack stands under the car; never the spare-wheel jack for work; ramps only when the wheels stay on. [Haynes]
- Battery: negative off first and on last; eye protection; insulated tools. Fuel: no ignition sources, extinguisher at hand. [Haynes]
- Hybrid and EV high voltage (orange cables): de-energizing follows the OEM procedure, with a wait for capacitors to discharge and rated gloves; this is trained-technician work. [mass.gov MassCAR, ALLDATA, Midtronics]
- Airbags (SRS), brake hydraulics, steering and suspension springs: consumer guides consistently list them as "leave to a professional" or "only with the right tools and procedure". [AAA, Jalopnik]

## Anti-hallucination design (adopted)

| Practice | How the team applies it |
|---|---|
| Ask before answering | **Intake gate**: no diagnosis, price or procedure without make, model, model year, version, engine, fuel, transmission and mileage in `garage/<car>/vehicle.md`. VIN when recalls or parts matter. |
| Claim-level citations | Reports carry `claims`: each factual claim with its kind, source, source tier and confidence. Code rejects a non-unknown claim with no source, high confidence without a tier 1 source, a spec without a tier 1 source, and any tier 3 claim above low confidence. |
| Explicit unknowns | `conf: "unknown"` is a valid, expected answer. Specs without a tier 1 source must use it. |
| Independent verification | `fact-checker` re-fetches every cited source for specs, procedures, prices and legal claims, without seeing the author's reasoning. Its findings send the answer back once; anything still unsupported is dropped or marked unverified. A Stop hook blocks the run from finishing until that check has run. |
| Deterministic tools for numbers | FIPE prices, recalls, VIN and DTC structure come from tools whose output is copied, not paraphrased. |
| Safety levels | Each procedure is green, amber or red (`shared/safety.md`). Red (airbags, high voltage, fuel lines under pressure, AC refrigerant, spring compressors) gets an explanation and a referral, never steps; code rejects a red report with procedure claims. |
| Confidence in plain words | The final answer to the human names the confidence, the sources and what to confirm with a professional. |

## Team (as built)

| Agent | Does | Model | Loaded |
|---|---|---|---|
| `orchestrator` | Intake, routing, gates, final answer in the human's language | sonnet | always |
| `mechanic` | Diagnosis from symptoms and codes, test plan, repair guidance with safety level | sonnet | always |
| `price-analyst` | FIPE, comparable listings, fair-price range, parts prices | haiku | always |
| `fact-checker` | Re-fetches sources and checks every claim; read-only | sonnet | always |
| `maintenance-planner` | Schedule and fluids from the owner's manual, service history | haiku | on demand |
| `buying-inspector` | Used-car checks: documents, history, inspection checklist, red flags | haiku | on demand |
| `paperwork-advisor` | IPVA, licensing, transfer, fines, recalls in Brazil | haiku | on demand |

Not built: a parts-finder agent (the price analyst covers part numbers and prices), an EV specialist (high voltage is red anyway), and live OBD by default (optional MCP).

## Sources

- FIPE API v2 OpenAPI: https://deividfortuna.github.io/fipe/v2
- FIPE API guide (endpoints): https://www.tabnews.com.br/dedx/guia-completo-da-api-fipe-como-consultar-precos-de-veiculos-no-brasil
- FIPE Go SDK (fipe.api.br, endpoint list): https://pkg.go.dev/github.com/fipe-api/go-sdk
- How FIPE is calculated: https://www.vrum.com.br/mercado/2026/04/7388484-como-a-tabela-fipe-e-calculada-entenda-o-que-define-o-preco.html
- FIPE MCP (mcp-dir): https://glama.ai/mcp/connectors/io.github.mcp-dir/fipe-mcp
- Senatran recall service: https://www.gov.br/pt-br/servicos/realizar-consulta-sobre-recall-de-veiculos
- NHTSA datasets and APIs: https://www.nhtsa.gov/node/102181
- NHTSA vPIC: https://vpic.nhtsa.dot.gov/api/
- OBDb: https://github.com/OBDb
- OBD-II MCP server: https://awesome.ecosyste.ms/projects/github.com%2Fpetrpatek%2Fobd2-mcp-server
- OBD-II MCP write-up: https://janspoerer.github.io/post/2025/10/18/mcp-obd-ii.html
- SAE J2012: https://saemobilus.sae.org/standards/j2012_202509-diagnostic-trouble-code-definitions
- Chatbot car-repair failures: https://findskill.ai/blog/chatgpt-car-repair-mechanics/
- Self-verification paper (caveat above): https://arxiv.org/html/2509.05741v1
- Claim verification survey: https://arxiv.org/html/2408.14317v2
- Haynes, servicing safely: https://us.haynes.com/blogs/tips-tutorials/how-service-car-safely
- High-voltage safety: https://www.mass.gov/info-details/high-voltage-safety-with-hybrids-and-electric-vehicles
- AAA, DIY vs professional: https://cluballiance.aaa.com/the-extra-mile/advice/car/when-car-care-is-diy-and-when-you-need-a-professional
- Laudo cautelar: https://autopapo.com.br/noticia/laudo-cautelar-veicular-o-que-e-valor-vistoria/

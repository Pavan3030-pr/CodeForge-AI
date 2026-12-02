# Product design direction
Sources reviewed: Devpost's DashAgent (Tableau Grand Prize), Aegis.dev (GenAI Dev Hackathon third place), Linear's UI redesign write-up, and LangSmith's evaluation product. The relevant principles are evidence-led workflow, clear status, aligned navigation, and comparative evaluation—not a claim that a particular palette wins hackathons.
- https://devpost.com/software/dashagenttool-custom-tableau-mcp-tool
- https://devpost.com/software/aegis-dev
- https://linear.app/now/how-we-redesigned-the-linear-ui
- https://www.langchain.com/langsmith/evaluation

CodeForge uses cobalt (#204cb8) for actions, mineral blue (#e5ebf6) for the canvas, periwinkle (#d6e0f1) for navigation, and ink (#1e2d47) for typography. Success/failure retain semantic colors. No pure-white page, dark theme, decorative gradients, or invented live metrics. Desktop uses persistent grouped navigation; smaller widths retain responsive menus. The landing example is explicitly illustrative and specific to Click. Existing evidence, package and run workflows remain intact. Browser screenshots, accessibility scans, overflow checks, and build budgets must pass before design approval. This initial implementation is not an independent design award or customer usability study.

## Approved Emerald & Champagne implementation
Replaces the earlier cobalt proposal with a light champagne canvas (#efe6d1), warm tinted surfaces (#f2ead7), emerald actions (#146447), and forest ink (#24352b). No white/blue canvas or dark theme. A lightweight original SVG illustrates source code, verification and evaluation packaging without external requests. Serif display headings reflect the chosen concept; the existing Manrope interface font is retained. The interactive landing example remains available below the illustration. The dashboard now derives validation outcomes and family distribution exclusively from loaded evidence, labels its provenance limitations, and shows no invented benchmark results. All pages inherit the new palette; final visual inspection and automated acceptance remain separate from judge preference.

# Brand Counterproof

**Build a brand that still makes sense when its logo disappears.**

Brand Counterproof is an open-source agent skill and Python toolkit for evidence-driven brand development. It helps teams explore competing creative directions, translate brand decisions into reusable design tokens, verify visual changes, and track the files and evidence behind each deliverable.

Instead of treating a polished mockup as proof of a strong identity, Brand Counterproof asks a harder question: **What would make this direction fail?**

> An AI-assisted branding workflow built around differentiation, reproducibility, and verification — not just generation.

[Read the skill](skills/brand-counterproof/SKILL.md) · [Research and synthesis](research/SYNTHESIS.md) · [160-source matrix](research/SOURCE-MATRIX.tsv)

## Why Brand Counterproof?

A brand is more than a logo, a color palette, or a prompt. It needs to communicate a recognizable promise across formats and remain coherent as its assets evolve.

Brand Counterproof approaches this in five steps:

1. **Define the promise.** Start from observable product behavior and the conditions that could disprove your claims.
2. **Compete on equal terms.** Compare independent concepts against the same brief, with blind review and repeatable evaluation settings.
3. **Encode decisions.** Turn an approved palette and brand constraints into portable design tokens.
4. **Test the output.** Check local web pages against approved browser screenshots and deliberately challenge the brand without relying on its name or logo.
5. **Verify the handoff.** Track asset versions, dependencies, proof files, and content hashes before release.

The repository contains both a **Korean-language Agent Skill** and a separate **Python CLI**. The skill guides creative decisions; the CLI automates specific reproducible checks. Installing the CLI does not automatically install or register the agent skill.

## Features

| Area | What it does |
| --- | --- |
| **Multi-agent creative competition** | Compare concepts from different creators and judges using consistent tasks, configurations, and seeds. Supports anonymized HTML review boards. |
| **Brand design tokens** | Generate `tokens.json`, `tokens.css`, and `contrast.json` from an approved brand contract. Optionally derive missing palette roles without overwriting specified colors. |
| **Visual regression** | Render local static HTML in Chromium across desktop/mobile and light/dark combinations, then compare it with approved baselines. |
| **Higgsfield generation workflow** | Plan asset requests offline; external quoting and generation require a configured adapter and explicit authorization. |
| **Asset and evidence integrity** | Register asset versions and dependencies; verify missing files, changed hashes, stale dependencies, and release evidence. |

These checks **do not** establish real-world brand recognition, legal rights, truth of supporting claims, or the quality of generated imagery. Synthetic fixtures are not real-model benchmark results.

## Quick start

Requires **Python 3.11+**. The core runtime uses the Python standard library; browser-based visual checks have optional dependencies.

```bash
git clone https://github.com/Duioolllll/barnding-skill.git
cd barnding-skill
python -m pip install .
brand-counterproof --help
```

Or run the CLI without installing the package:

```bash
# macOS / Linux / WSL
PYTHONPATH=src python3 -m brand_counterproof --help
PYTHONPATH=src python3 -m brand_counterproof competition --fixture --plan
```

```powershell
# Windows PowerShell
$env:PYTHONPATH = "$PWD\src"
py -3 -m brand_counterproof --help
py -3 -m brand_counterproof competition --fixture --plan
```

The `--fixture` mode uses offline sample inputs; it does not call AI models or incur generation charges.

### Use it as an agent skill

Copy the complete [`skills/brand-counterproof`](skills/brand-counterproof) directory into the skill directory supported by your agent, then consult [`SKILL.md`](skills/brand-counterproof/SKILL.md) for triggers and workflow instructions. Keep its `references/`, `scripts/`, and other supporting files together. The standalone Python CLI is optional and installed separately.

## Workflow

### 1. Compare creative directions

```bash
brand-counterproof competition --config .work/operators.json --plan
```

Create a competition configuration from the [competition guide](docs/competition.md). Inspect external adapter commands, data exposure, and cost before explicitly allowing execution. Blind comparison helps structure a review but is not a substitute for user testing.

### 2. Compile a brand system

Start with the [brand contract template](skills/brand-counterproof/references/brand.template.json), fill in the required brand identity and approved primary color, and save it to `.work/brand.json`.

```bash
brand-counterproof tokens .work/brand.json --out .work/out --derive
```

Outputs:

- `tokens.json` — structured design tokens
- `tokens.css` — reusable CSS variables
- `contrast.json` — reported color-contrast checks

Review the contrast results and command exit status before using the generated tokens. See the [token guide](docs/tokens.md).

### 3. Check visual consistency

```bash
python -m pip install ".[visual]"
python -m playwright install --only-shell chromium

# Create a baseline only after manually reviewing the page
brand-counterproof visual approve .work/dist/index.html --baseline .work/baselines --out .work/first

# Compare future changes without updating the approved baseline
brand-counterproof visual check .work/dist/index.html --baseline .work/baselines --out .work/reports
```

Run baseline and regression checks with consistent browser versions, fonts, and operating systems. Screenshot differences do not cover all interactive or accessibility problems. See the [visual testing guide](docs/visual.md).

### 4. Plan generated assets

```bash
brand-counterproof higgsfield plan .work/request.json --tokens .work/out/tokens.json
```

This prepares an offline, hashed generation plan. External estimates or generation require a configured authenticated CLI, reviewed execution settings, and, for actual runs, explicit credit controls. **Planning is not generation.** See the [Higgsfield guide](docs/higgsfield.md).

### 5. Verify deliverables and evidence

```bash
python skills/brand-counterproof/scripts/check_brand.py .work/brand.json --release

# Register only reviewed asset versions
brand-counterproof evidence adopt .work/plan.json --registry .work/out/registry.json

# Verify before handoff without rewriting the registry
brand-counterproof evidence verify .work/out/registry.json --release
```

Evidence checks detect file absence, hash mismatches, and out-of-date dependencies. They cannot establish whether a claim or license is truthful. Preserve the registry in a trusted location or reviewed commit. See the [evidence guide](docs/evidence.md).

## Project structure

```text
skills/brand-counterproof/   Agent skill, templates, scripts and references
src/brand_counterproof/     Python CLI: competition, tokens, visual,
                            higgsfield and evidence
docs/                       Detailed guides for each workflow
research/                   Source matrix and design synthesis
tests/                      CLI and integration tests
.github/workflows/          CI configuration
pyproject.toml              Python package metadata
```

## Testing

```bash
python -m unittest discover -s skills/brand-counterproof/tests -v
python -m unittest discover -s tests -v
```

For optional browser integration checks, install the `visual` dependencies and Chromium, then run:

```bash
BRAND_VISUAL_INTEGRATION=1 python -m unittest discover -s tests -p test_visual.py -v
```

CI separates standard tests from Chromium checks. Real paid model evaluation, external content generation, and publication are not part of the default test suite.

## Research and attribution

Brand Counterproof was informed by a documented review of **160 distinct source skills across 52 GitHub repositories** (research snapshot: December 16, 2026). The [source matrix](research/SOURCE-MATRIX.tsv) records references and decisions, while the [synthesis](research/SYNTHESIS.md) explains which design principles were adopted, adapted, or rejected.

The project does **not** bundle copies of those original skill files. Among the referenced sources are the [Higgsfield skills](https://github.com/higgsfield-ai/skills) and the [Agent Skills specification](https://agentskills.io/specification).

## Safety and release boundaries

- Keep client briefs, credentials, generated files, and unreleased assets out of Git history (for example, in the ignored `.work/` directory).
- Review what an adapter will send externally before enabling model calls or paid generation.
- Approve visual baselines deliberately; never silently replace baselines after a failed comparison.
- Treat model scores, accessibility checks, and evidence verification as bounded technical signals rather than universal proof of brand quality.
- Confirm factual claims, usage rights, and permissions independently before public release.

## License

**No distribution license has been declared in this repository yet.** Until a `LICENSE` file is added, do not assume the code is licensed for reuse or redistribution beyond rights applicable by law. The repository owner should select a license before inviting external reuse.

---

**Brand Counterproof** — Make the brand. Challenge the brand. Keep the evidence.

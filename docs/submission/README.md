# Submission | December 6, 2026

**CodeForge AI — TechGaint** · Innodata Challenge 01

This directory is the public submission index. The downloadable handoff ZIP is distributed separately; large media and task archives are not stored in this Git tree. File hashes in [ARTIFACTS.sha256](ARTIFACTS.sha256) identify the exact packaged files.

## Main demonstration

The generated business-rules task adds an `allowed_extensions` parameter to Click's Path type. After independent test strengthening, a deterministic source-level repair made unexpected rejection of valid input an explicit assertion failure. Two tests were normalized. The original reference and three proposed mutants were retained, and all seven Harbor trials were rerun.

| Check | Reported outcome |
|---|---:|
| NOP | 0.0 |
| Oracle | 1.0 |
| Oracle repeatability | 3/3 |
| Mutant 1 reward | 0.75 |
| Mutant 2 reward | 0.50 |
| Mutant 3 reward | 0.75 |
| Mutations detected | 3/3 |

[Operator transcript excerpt](primary-task-transcript.txt) is the source of these reported results, not the original raw Harbor files. The successful repair revision is [360da29](https://github.com/Pavan3030-pr/CodeForge-AI/commit/360da295e5b62b5bd5be849d54ab30837c9dd62b). The raw task and validation artifacts are not in the downloadable archive.

## Supplementary validation evidence

The separately distributed assisted evidence archive contains five distinct AI-assisted samples: strict DateTime mode, parent-only context lookup, duplicate option registration protection, filename control-character escaping and full-word confirmation mode. It has 35 unique Harbor trials, 85,190 regression passes, zero regression failures and 15/15 detected mutants. The December 6 archive audit rechecked 60 package hashes. These are not five autonomously generated packages.

## Handoff package

| Path in the ZIP | Purpose |
|---|---|
| `presentation/CodeForge_AI.pptx` | Editable official 11-slide presentation |
| `presentation/CodeForge_AI.pdf` | Presentation preview |
| `documentation/Technical_Explanation.pdf` | Five-page technical explanation and architecture |
| `demo/CodeForge_AI_Demo.mp4` | 95-second Full HD walkthrough |
| `evidence/assisted-task-packages.zip` | Five assisted packages and raw Harbor evidence |
| `evidence/evidence-audit.json` | Results and limitations |
| `evidence/primary-task-transcript.txt` | Operator-reported successful generated task |
| `evidence/browser-fixture-report.json` | Separate deterministic browser-fixture evidence |
| `source/archived-production-release.zip` | Checksummed earlier deployment artifact |
| `source/README.md` | Pinned source, setup and replay references |
| `SHA256SUMS.txt` | File-integrity manifest |

ZIP name: `TechGaint_CodeForge_AI_Final_Submission_Dec6.zip` (18,439,171 bytes). SHA-256: `56816c7739b54af93bef56bcebc88810a6dc399f1c2497bf42eea95bb44c9baf`. All 12 payload checksums and the ZIP CRC passed in the local packaging audit.

## Engineering and cost boundaries

- Full engineering source: [c385e96](https://github.com/Pavan3030-pr/CodeForge-AI/tree/c385e96d1eba5f1235ad0d79430d506ad88a0e2b); archived deployment release: `c9f1dea8558edf64408914d6ddae82f740d0dba4`.
- The final generation attempt consumed 56 physical requests, ended after 34 minutes 14 seconds with exit status 2 and retained one accepted package. Four task families remained incomplete.
- Staged model: Gemini 3.5 Flash Lite, operator-confirmed free tier. API cost metadata was unavailable; billing is not independently reconciled.
- Model and tool disclosures: staged Gemini generation, earlier OpenRouter/free-model probes and AI-assisted construction, Python/pytest, Docker/Harbor, React/TypeScript, FastAPI/SQLite, Git/GitHub Actions and synthetic Indian-English narration. See the technical explanation for design and assumptions.
- The video is an actual earlier browser interaction with deterministic fixtures, followed by a labeled transcript-based evidence chapter. It is not fresh inference or an authenticated Azure browser session. See [video provenance](VIDEO_PROVENANCE.md).

The official five-task automated generation requirement is incomplete. Final independent novelty and solver benchmarking, raw primary artifact inspection, and authenticated judge access remain unverified. This is a partial submission, not a claim of full competition compliance.

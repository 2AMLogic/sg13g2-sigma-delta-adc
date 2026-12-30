# sg13g2-sigma-delta-adc — agent instructions

Open-source canary block: a switched-capacitor delta-sigma ADC on the IHP SG13G2 PDK,
designed and verified by AI agents — a **mixed-signal** block.

- **PDK**: IHP SG13G2 (open PDK).
  Digital: cocotb + Icarus, Yosys, OpenROAD. Analog: xschem + ngspice.
  Layout, DRC, and LVS go through klayout-tools (`klt`).
- **Friction protocol (the canary's job)**: every time klayout-tools is
  awkward, missing a capability, or wrong for what you need, file an issue at
  `2AMLogic/klayout-tools` describing the tool gap generically — that tracker is
  scoped to the tool, so keep design-specific detail (spec values, this repo's
  content) out of it and describe the gap, not the design.
- **Verification is the product**: no claim without a testbench. Recorded
  results are append-only evidence; a result is not superseded by deletion, it
  is superseded by a later record that says why.
- Spec changes go through `spec/` with a decision record. Agents do not relax
  the ratified spec to make a result pass.
- **Ratification is a merged PR, and the status line merges with it.**
  Open the record's PR with `Status: proposed`. When ready, set
  `Status: RATIFIED` or mark only the ratified rows for a partial ratification.
  Push the status change in the ratifying PR before requesting any review.
  A change to a spec row or bound needs an EE review and a market review; a
  process record (no spec row or bound) needs only the EE review, and a record
  whose classification is unclear gets both. The reviewers must be distinct,
  and neither may have authored the PR or the design. They follow
  centrally pinned instructions and record their reviews against that head.
  Once every review that applies approves the current head, merge it. The
  operator does not sign off first (operator ruling of 2026-12-25;
  `2AMLogic/loom#16708`) and can veto for 24 hours after the merge. Do not
  wait for `2am/ratification`: nothing posts it here. If you push again,
  repeat the reviews that apply on the new head. Keep reviewer files out of
  this repo.

- **Include `kT/C` noise, switch charge injection, and finite OTA gain/slew before claiming `SNDR`.** A noiseless SPICE transient run measures only quantization noise and overstates `ENOB` by several bits. Size `cap_cmim` (1.35–1.65 fF/µm² over corners) from thermal-noise and settling budgets, and check every switch gate against SG13G2's 3.3 V HV / 1.65 V LV `VGS` ratings.

## Harness bootstrap

Extend `sim/harness/` and `flow/` from two sibling pairs (issue #2):

- `2AMLogic/sg13g2-sar-adc` and `2AMLogic/sg13g2-opamp` for IHP SG13G2 `.osdi` device models, `cap_cmim` corner decks, and `klt` DRC/LVS setup.
- `2AMLogic/gf180-sigma-delta-adc` and `2AMLogic/sky130-sigma-delta-adc` for the `sinc³` digital decimation filter RTL/cocotb suite and Hann-windowed `SNDR`/`ENOB` FFT scoring scripts.

<!-- BEGIN LOOM ORCHESTRATION -->
This repository uses [Loom](https://github.com/2AMLogic/loom) for AI-powered development orchestration — see the Loom repository for the full guide (roles, labels, worktrees, configuration). When installed, Loom also writes a locally-substituted copy of that guide to `.loom/CLAUDE.md`.

Work is coordinated through `loom:` labels on issues and pull requests, and the same roles run either under `loom-daemon` or by hand in an attended session — daemon mode is optional. Create the labels once with `.loom/scripts/sync-labels.sh` (an install ships `.github/labels.yml` but does not create the labels on the forge). A pull request ready for review carries `loom:review-requested`; Judge reviews it and applies `loom:pr` (approved) or `loom:changes-requested`; Doctor fixes a `loom:changes-requested` pull request and returns it to `loom:review-requested`. Only a `loom:pr` pull request gets merged, and always via this repo's merge script (`.loom/scripts/merge-pr.sh`) — never a raw forge merge command such as `gh pr merge`. Full state machine: `.loom/docs/label-state-machine.md`.
<!-- END LOOM ORCHESTRATION -->

<!-- BEGIN REPO-SKILLS -->
This repository has [Repo Skills](https://github.com/2AMLogic/repo) v0.31.18 installed —
general repository hygiene and environment commands invoked as `/repo:<command>`. Run
`/repo:help` for the command list, or see `.claude/skills/repo/SKILL.md` for the full
guide. Hygiene commands apply safe, reversible fixes by default and report each
change; run with `--ask` to review first, and `--prune` to allow irreversible
removals. Managed by `install.sh` — edit outside the markers only.
<!-- END REPO-SKILLS -->

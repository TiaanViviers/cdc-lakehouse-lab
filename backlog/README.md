# Ticket registry

`tickets.yaml` reserves project ticket IDs in `phase.sequence` form and will map them to GitHub issue numbers when published.

The approved [numbering policy](../docs/issue-conventions.md) is `1.12 Implement Python generator` for phase 1, ticket 12. GitHub issue number `#NN` is separate and allocated by GitHub.

- [Phase 0 — Foundation](phase-0.md) is published. The [closeout and approval gate](../docs/phase-0-closeout.md) records the handover status.
- [Phase 1 — Operational Source Simulator](phase-1.md) is published. The registry maps its stable IDs to GitHub issues.
- [Phase 2 — DuckPipe CDC](phase-2.md) records the concluded DuckPipe investigation. M2 remains unmet; [corrective dispositions](phase-2-corrections.md) and [handover workflow](../docs/project-management.md#approved-phase-3-publication-and-phase-2-transition) are recorded.
- [Phase 3 — Standalone shared DuckLake](phase-3.md) is approved and published. The registry maps all nine tickets to verified GitHub issue numbers.
- [Phase 4 — Windmill transformations](phase-4.md) is approved and published as issues #85–94. The publication record is under review.

Populate the registry in a reviewed backlog-planning PR before issue creation. After publication update `github_issue` and `status`. Never recycle used IDs.

Ticket planning is **per phase**, not upfront for the whole roadmap. See [GitHub project workflow](../docs/project-management.md). Every phase includes a **final handover issue** to approve/create the *next* phase milestone and its tickets before closing the current one. Do not pre-register unreviewed future-phase tickets.

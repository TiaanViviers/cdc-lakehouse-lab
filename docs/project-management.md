# GitHub project workflow

A deliberately lightweight workflow for **one maintainer plus coding agents**.

## Configured GitHub resources

The [CDC Lakehouse Lab Project](https://github.com/users/TiaanViviers/projects/3) is linked to this repository. Its Board view groups by Status, with **Backlog**, **Ready**, **In Progress**, and **Done**. As of 2026-12-01, milestones 1 and 2 are closed, [Phase 2 milestone 3](https://github.com/TiaanViviers/cdc-lakehouse-lab/milestone/3) remains open during handover. [Phase 3 milestone #4](https://github.com/TiaanViviers/cdc-lakehouse-lab/milestone/4) has the nine approved issues. #47 remains open in Backlog until the [publication record](../backlog/phase-3.md#verified-publication) is merged and verified. The seven workflow labels below are the allowed set.

To add an approved issue, open it on GitHub and select the Project in its **Projects** sidebar, then set Status to Ready or Backlog. Alternatively, run `gh project item-add 3 --owner TiaanViviers --url <issue-url>` and set its Status on the board. Project access through `gh` requires the `project` authentication scope. No manual board setup remains.

Verification used GitHub CLI 2.45.0: `gh project list --owner TiaanViviers --limit 100 --format json`, `gh project field-list 3 --owner TiaanViviers --format json`, and GitHub's GraphQL API confirmed the owner, repository link, Board layout, Status grouping and options. `gh label list -R TiaanViviers/cdc-lakehouse-lab --limit 100` and `gh api 'repos/TiaanViviers/cdc-lakehouse-lab/milestones?state=all&per_page=100'` confirmed the labels and sole milestone. The original board and repository issue list were empty at setup. CLI syntax was checked with `gh project --help` and [the GitHub CLI manual](https://cli.github.com/manual/gh_project); GraphQL capabilities were checked against the live schema. These observations describe setup, not implementation research results.

## One project board

Create **one GitHub Project** called `CDC Lakehouse Lab` (a **Board** view) and add this repository's issues. Use exactly four Status options:

| Status | Meaning |
| --- | --- |
| **Backlog** | Proposed or approved work that cannot start yet, including work blocked on another ticket |
| **Ready** | Scoped, reviewed, and unblocked; safe for a coding agent to pick up |
| **In Progress** | Someone or an agent is actively working on it; link the PR or experiment |
| **Done** | Acceptance criteria verified, evidence/notes recorded, required PR merged or experiment concluded |

Use the board for visibility, not as an additional specification database. **GitHub Issues are the source of truth** for task descriptions, dependencies and outcomes. Move statuses manually at first; don't build automation or custom fields unless a real need emerges.

## Milestones — one active phase at a time

- Create **`Phase 0 — Foundation`** to start. Its scope is defined in [the roadmap](roadmap.md).
- The current phase's issues belong to its GitHub **milestone**. Avoid separate `phase:X` labels; milestones already provide phase grouping.
- **Do not create milestones for future phases in advance.** The milestone for phase N+1 is created during the final transition ticket for phase N, after learning from that phase.
- No artificial dates or sprints. Progress is determined by objective acceptance gates, not calendar time.
- A GitHub Project board is shared across all phases; completed issues remain on it with Status **Done**.

## Minimal labels

Create only these labels; add none when they do not help triage.

| Label | Usage |
| --- | --- |
| `feature` | Implementation of a capability |
| `research` | Hypothesis-driven experiment or compatibility investigation |
| `bug` | Reproducible defect or regression |
| `docs` | Documentation-only task |
| `priority:high` | Unblocks the critical path or urgent correctness issue |
| `priority:low` | Useful but not on the critical path |
| `blocked` | Cannot progress until a specified dependency is resolved |

Normal priority is **unlabelled**. Use at most one primary work-type label where practical. A blocker must be explained in the issue, not merely labelled. No per-area, per-status or per-phase labels initially.

## Stable ticket names

Every issue title starts with `<phase>.<sequence>` followed by a concise imperative title, such as `1.12 Implement Python generator`. Sequence values are **strings**, independently allocated per phase; the GitHub issue number (e.g. `#28`) is separate. See [issue conventions](issue-conventions.md) and [ticket registry](../backlog/tickets.yaml).

## Plan only one phase ahead

1. **Before beginning Phase N:** Review current docs, findings, ADRs and the roadmap. Draft just Phase N tickets with hypotheses, scope, dependencies, acceptance criteria and verification evidence. Reserve IDs in `backlog/tickets.yaml`.
2. Review the draft backlog, then create the **current phase milestone** (for Phase 0, manually during initial setup), publish its approved tickets, associate them with that milestone and add them to the Project board.
3. Place unblocked reviewed issues in **Ready**, future/blocked work in **Backlog**; move work to **In Progress** when started, and **Done** only after evidence and review.
4. Discoveries during the phase may require new/revised issues and ADRs. Do not pre-create a fixed backlog for phases N+1, N+2, etc.
5. The **final issue to be completed in every milestone** is the **phase transition/handover ticket** described below.

## Mandatory final transition issue

**Every phase milestone must contain one `Plan Phase N+1 and publish its tickets` issue**, drafted along with that phase's other tickets. For example, a Phase 0 issue could be titled `0.7 Review Phase 0 and prepare Phase 1 backlog` (illustrative ID, not reserved).

Treat it as the **last issue to CLOSE/complete**, not necessarily the largest numeric ID: research may require adding new phase issues with higher sequence numbers. Do not renumber a published handover ticket to keep it numerically last.

### Transition issue acceptance criteria

- [ ] Confirm the current milestone's technical acceptance gate, tests, experiment reports and open blockers. Document unresolved risks.
- [ ] Update architecture, research question statuses, ADRs and roadmap to reflect **what was actually learned**.
- [ ] Re-scope the **next phase only** using that evidence; produce small agent-ready issues with stable `(N+1).sequence` identifiers and measurable acceptance criteria.
- [ ] Review and approve the next phase backlog; check ID collisions and update `backlog/tickets.yaml`.
- [ ] Create **`Phase N+1 — <name>`** GitHub milestone, publish the approved next-phase tickets, assign milestones, and put them on the same Project board (Ready/Backlog).
- [ ] Close the current milestone and then mark this transition issue Done. It is the **last phase work item** to be completed.

**Phase 8 exception:** There is no Phase 9 in the current plan. The final Phase 8 ticket is `Review findings and close out the research project` (or a reviewed successor-phase proposal if the roadmap evolves); it closes with a final feasibility report rather than inventing Phase 9 tickets.

### Planning exception

For Phase 0, create its own milestone as part of the initial GitHub setup **before** publishing Phase 0 tickets. We intentionally do not publish those tickets until they have been planned together.

## Approved Phase 3 publication and Phase 2 transition

The following is a post-approval procedure for [2.10 / #47](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/47). First record explicit maintainer approval of the reviewed planning PR and exact [Phase 3 ticket set](../backlog/phase-3.md), contract, candidate pins, M3 checks, dependencies and proposed Ready list. Use the reviewed revision on main. Technical Phase 2 disposition stays **M2 unmet**.

1. Refresh state. Check duplicate IDs and titles across the registry and all open/closed issues. Confirm the planned labels exist and check existing milestones and Project 3 fields/items. Check the current credential can modify issues/milestones and Project 3. On any missing permission, record the failed operation and actual remote state. Resume using existing artifacts to avoid creating duplicates.

   ```bash
   repo=TiaanViviers/cdc-lakehouse-lab
   owner=TiaanViviers
   gh issue list -R "$repo" --state all --limit 500 --json number,title,state,milestone,url
   gh api --paginate "repos/$repo/milestones?state=all"
   gh label list -R "$repo" --limit 100
   gh project view 3 --owner "$owner" --format json
   gh project field-list 3 --owner "$owner" --format json
   gh project item-list 3 --owner "$owner" --limit 300 --format json
   ```

2. Create exactly one next milestone if absent. Save its returned number and URL. Create the approved tickets with their full reviewed body from a file, exact stable title and only registry labels. Use the corresponding existing issue on retry, after verifying the stable title and scope.

   ```bash
   gh api -X POST "repos/$repo/milestones" \
     -f 'title=Phase 3 — Standalone Shared DuckLake' \
     -f 'description=Standalone DuckLake catalog, S3 Parquet, deterministic Bronze and independent M3.'
   gh issue create -R "$repo" --title "$approved_title" --body-file "$approved_body" \
     --label "$approved_primary_label" --milestone 'Phase 3 — Standalone Shared DuckLake'
   ```

   Add a second `--label priority:high` only where approved. After issues exist, include verified issue URLs for dependencies in their bodies. For real blocked-by edges use the dependency's numeric database ID from `gh api "repos/$repo/issues/$dependency_number" --jq .id`. Check the existing edges before adding. Use the I/R/G body to explain what can start early, and preserve Phase 2's native links as historical context. [Issue dependency API](https://docs.github.com/en/rest/issues/issue-dependencies)

   ```bash
   gh api -X POST "repos/$repo/issues/$issue_number/dependencies/blocked_by" \
     -F "issue_id=$dependency_database_id"
   gh api "repos/$repo/issues/$issue_number/dependencies/blocked_by"
   ```

3. Add each issue to Project 3 if missing. Use `project view` and `field-list` output for project ID, Status field ID and matching option ID. Use the actual board item ID from `item-add` or `item-list`. Assign 3.1–3.3 Ready if still unblocked, and 3.4–3.9 Backlog.

   ```bash
   gh project item-add 3 --owner "$owner" --url "$issue_url" --format json
   gh project item-edit --id "$item_id" --project-id "$project_id" \
     --field-id "$status_field_id" --single-select-option-id "$status_option_id"
   ```

4. Verify Phase 2 closed issues #38–46 and #59–61 are on Project 3 as Done. Correct mismatches using the same item commands without reopening issues. Record #46 as a completed gate investigation with M2 unmet, #59 as completed negative research, #60 as discontinued with an unresolved defect, and #61 as cancelled without revalidation. Done is a board lifecycle status. Only separate gate evidence supports a technical pass.
5. Read back Phase 3 issue details, exact labels, milestone, links, dependencies and board status, and update `backlog/tickets.yaml` with verified GitHub issue numbers, `status: published` and links in the publication record. Submit the registry and publication record for review and confirm it is on main. Record approval and verified outcomes on #47.
6. Verify #47 is the sole remaining Phase 2 issue. Close milestone 3, then complete #47 last and set its board item to Done. Re-query both milestones, #47 and the board, and record the results. Keep M2 explicitly unmet in the closing note.

   ```bash
   gh api -X PATCH "repos/$repo/milestones/3" -f state=closed
   gh issue close 47 -R "$repo" --reason completed
   gh project item-edit --id "$handover_item_id" --project-id "$project_id" \
     --field-id "$status_field_id" --single-select-option-id "$done_option_id"
   gh api "repos/$repo/milestones/3"
   gh api "repos/$repo/issues/47" --jq '[.state,.state_reason,.html_url]'
   gh project item-list 3 --owner "$owner" --limit 300 --format json
   ```

## Setup reference via GitHub website

These are reference steps for a new environment; the resources above have already been configured:

1. On your GitHub profile, open **Projects → New project → Board**. Name it `CDC Lakehouse Lab`; configure Status: Backlog, Ready, In Progress, Done. Add issues from `TiaanViviers/cdc-lakehouse-lab` as they are created.
2. In the repository, open **Issues → Milestones → New milestone**. Create `Phase 0 — Foundation` without a due date.
3. Open **Issues → Labels → New label** and create the seven labels listed above (reuse existing exact matches).
4. When Phase 0 tickets are approved, create them with the `0.N` title prefix, assign the Phase 0 milestone, and add them to the board.

No Project automation, sprints, custom fields, complex label hierarchy or deadlines are necessary.

## Review/close rules

- A PR may be merged only after tests/validation and documented evidence; an experimental ticket can close with a negative or blocked conclusion if its research protocol was fulfilled.
- Do not mark the transition issue Done merely because all other issues are closed; the next milestone and **reviewed tickets must already exist**.
- Keep the milestone handoff issue open if there are unresolved decisions that prevent responsible next-phase planning.

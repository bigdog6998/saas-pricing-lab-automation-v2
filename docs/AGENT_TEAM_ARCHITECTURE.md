# SaaS Pricing Lab consolidated agent team

## Design goal

Provide the responsibilities of the proposed 15-role team without operating 15
independent AI services or making a separate Gemini request for each role.
The implementation groups those roles into five execution pools and reuses
existing deterministic specialist reports in `src/assistant_suite.py`,
`src/research_guardrails.py`, diagnostics, backup, legal-page, and workflow code.

## Five execution pools

1. **Executive:** CEO/Operations Manager, Chief Strategy Officer, Project Manager.
2. **Content intelligence:** Research Director, Content Strategy Manager, SEO Specialist,
   Content Refresh Manager.
3. **Content production:** Article Writer, Editorial Editor, Independent Fact-Checker.
4. **Platform reliability:** Senior Engineer/Debugger, Website Health/Performance Engineer,
   Backup/Disaster Recovery Manager, Security/Privacy Officer.
5. **Growth and compliance:** AdSense/Growth Manager.

The manifest retains all 15 role names and descriptions. Specialist capabilities
such as competitor intelligence, internal linking, schema, accessibility,
originality, legal-page monitoring, publishing readiness, and AdSense policy
review are handled as checklists or extensions of the relevant pool rather than
additional always-running agents.

## Cost controls

- The coordinator and operations brief are deterministic Python; they add **zero
  Gemini calls**.
- Existing article research and evidence audit remain the only model-backed work
  in this layer. No model call is added for CEO reports, agent routing, debugging
  handoffs, or specialist summaries.
- Roles consume shared reports and cached/checkpointed evidence rather than
  repeating research.
- No separate always-on process, hosted agent service, or paid external API is
  introduced.
- Any future model-backed task must use the existing bounded Gemini retry and
  usage-ledger controls, and must be separately reviewed before activation.

## CEO / operations manager

`build_operations_brief` prioritizes only supplied diagnostics, quality reports,
backup reports, and connected performance snapshots. Missing analytics remain
unavailable; it does not invent traffic, revenue, AdSense approval, or policy
status. It is an advisory summary, not a workflow controller.

## Senior engineer / debugging agent

`build_engineering_handoff` creates a bounded, redacted report from local
diagnostics. It strips common credential patterns, limits record counts and
field lengths, and does not include raw environment variables, article bodies,
or secrets. It does not fetch GitHub logs, create branches, write files, open
pull requests, merge code, or deploy.

The engineer role may be extended to prepare offline reproductions, regression
tests, and proposed patches. Any patch must be reviewed and tested; merging,
deployment, WordPress writes, publishing, outreach, secret access, budget
changes, backup deletion, and safety-gate overrides remain forbidden.

## Human control and activation

- Default mode is `offline_advisory`.
- No autonomous GitHub write permissions are granted by this module.
- No direct connection to a particular ChatGPT conversation is claimed. A
  sanitized handoff report can be brought into a ChatGPT conversation for review.
- No continuous website monitoring is claimed. Monitoring requires a separately
  approved workflow and data source.
- No live Gemini calls, WordPress requests/writes, publishing, or schedule
  activation are performed by these additions.
- The existing independent quality and publication gates remain authoritative;
  the CEO cannot overrule them.

# Self-service requests, approvals, schedules and cost metrics (roadmap items 4 and 5)

## Requests -> approval -> auto-provision -> TTL cleanup

- **Portal -> Requests** (`/requests`): any user can request a workspace (template, size, network profile, TTL up to
  `max_ttl_hours`) or a Windows licence seat, with a justification.
- Templates in `policy.json approvals.require_approval_templates` (windows-kvm, windows11-kvm) can *only* be obtained
  this way. Other templates can still be created directly within quota.
- **Approver:** an owner of the request's project (project-owner role), otherwise a hub-admin. Self-approval is never allowed.
  Approvers see pending requests on the same page and approve or reject them with a note.
- On approval the portal provisions automatically through the same code path as direct creation (quota checks, network profile,
  secrets, licence seat checkout). The approved request overrides the personal quota (`override_user_quota`). Failures are recorded on the request.
- **TTL:** a background job stops and deletes (`on_expiry`) expired request workspaces and releases licence seats. Everything is
  audited (`request.create/approve/reject/provisioned/expired`). The `RequestsAwaitingApproval` alert fires after 24 h.

## Idle auto-shutdown

Coder template schedules from `policy.json schedules` (default autostop TTL + activity bump per template, for example kali 4 h, jupyter
8 h + 2 h bump) are pushed by the portal at startup and from **Admin -> Reclaim**, which lists them. The existing portal idle reclaim
keeps working on top of this. Pinned demo workspaces have no TTL.

## Cost dashboards and metrics

The portal exports per-project metrics from the billing model: `devhub_project_cost_rand_month`, running and idle workspace counts,
CPU/mem allocated, licence seats in use, and request counts by status. Grafana **"CSIR Dev Hub - Cost & Usage"** shows monthly cost per
project, running versus idle workspaces, idle cost wasted, licence pool use, cAdvisor CPU/memory per workspace container, and backup age and off-site status.

## Verify

Unit tests `stack/portal/tests/test_roadmap.py` and e2e `scripts/test-portal.py` R1-R8: request, self-approval refused,
approve, provisioned workspace running, expiry clean-up, schedules pushed, metrics exposed, alert webhook auth.

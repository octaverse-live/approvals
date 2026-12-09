<p align="center"><img src="static/description/banner.png" alt="Odoo Approval Workflows: Multi-Level Approval by Amount for Odoo 20" width="100%"></p>

# Odoo Approval Workflows: Multi-Level Approval by Amount for Odoo 20

Put any button behind approval: steps by amount, separation of duties, delegation, reminders and escalation, with every decision in the chatter. Works on Odoo 20 Community, and on Enterprise without Studio.

Octaverse Approval Workflows is a free, open-source module by [Octaverse](https://octaverse.live) for Odoo 20 Community and Enterprise.

> **Step-by-step guide:** [multi-level approval workflows in Odoo 20](https://octaverse.live/knowledge-hub/odoo-approval-workflows), with screenshots, a 4:32 video walkthrough and a free [Approval Matrix (Excel)](https://github.com/octaverse-live/knowledge-hub/raw/refs/heads/main/Approval_Matrix.xlsx).

## Screenshots

<p align="center"><img src="static/description/screenshots/01.jpg" alt="Odoo 20 Approval Workflows: Past the manager and finance, waiting for the CFO, with Approve and Reject" width="100%"><br><em>Past the manager and finance, waiting for the CFO, with Approve and Reject</em></p>

<p align="center"><img src="static/description/screenshots/02.jpg" alt="Odoo 20 Approval Workflows: A workflow: three steps by amount" width="100%"><br><em>A workflow: three steps by amount</em></p>

<p align="center"><img src="static/description/screenshots/05.jpg" alt="Odoo 20 Approval Workflows: My Approvals: four requests approved at once" width="100%"><br><em>My Approvals: four requests approved at once</em></p>

<p align="center"><img src="static/description/screenshots/09.jpg" alt="Odoo 20 Approval Workflows: Approval voided after the total changed" width="100%"><br><em>Approval voided after the total changed</em></p>

## Features

- **Any button.** A workflow names a document (purchase order, vendor bill, payment, anything), the button's method
  (`button_confirm`, `action_post`...) and a filter. When a matching record's button is called, the action doesn't
  run: an approval request is created and the document shows who it's waiting for. The check runs on the server, so
  clicks, list actions and RPC calls are all intercepted.
- **Steps by amount.** Each step applies from an amount, converted to company currency. Steps run level by level;
  steps on the same level run in parallel. A step can need several approvals (e.g. 2 of a group).
- **Approvers:** specific users, a group, a user field on the document, or the requester's manager (with Employees).
- **Separation of duties.** The requester can't approve their own request (unless the workflow allows it). One
  person can't approve two steps of one request, directly or as a delegate.
- **Decide anywhere:** Approve and Reject on the document, My Approvals (bulk approve and reject), and the email
  sent to approvers. Rejecting needs a reason, which the requester sees.
- **The button runs after the last approval**, once, as the requester. If it fails, the error is recorded and the
  requester or an approval manager can run it again.
- **Delegation** for a date range, for all workflows or some. Delegates get the to-dos; decisions show "approved on
  behalf of".
- **Reminders and escalation** (hourly scheduled action): a reminder after N hours, and after M hours the step is
  added to a named user or group.
- **Void on change.** If the amount or any field you choose changes after a request (pending or approved), the
  approval is voided with the old and new values, and the button asks again.
- **History and reports:** every event in the document's chatter and on the request; Requests and Decisions
  analysis (pivot, graph) with hours to decide; Overdue filter.
- **Templates** (turned off): purchase orders over $10,000, vendor bills over $5,000, sales orders with a discount
  above 15%, outgoing payments over $25,000, bank account changes (Octaverse Bank Change Control). Only for apps that
  are installed; *Configuration › Workflows › Add Templates* adds the rest later.

## Configuration

*Approval Workflows › Configuration › Workflows* (Approval Manager group; administrators have it). Fill in the
document, the button method (turn on developer mode and hover over the button to see it), the amount field, the
fields that void an approval, and the steps.

Menus: *My Approvals*, *All Requests*, *Delegations*, *Reporting › Requests / Decisions*.

## Notes

- Code running as superuser (for example online payment confirmation from the portal) isn't intercepted.
- Model names (`approval.workflow.*`) don't clash with Odoo Enterprise's Approvals app.
- Depends only on `mail`. Tests cover every acceptance criterion (25 tests, need Purchase installed).

## In the guide

The guide walks through a real scenario in Odoo 20. Jump to:

- [What Odoo Does](https://octaverse.live/knowledge-hub/odoo-approval-workflows#native)
- [Set Up a Workflow](https://octaverse.live/knowledge-hub/odoo-approval-workflows#setup)
- [Asking for Approval](https://octaverse.live/knowledge-hub/odoo-approval-workflows#asking)
- [Approve or Reject](https://octaverse.live/knowledge-hub/odoo-approval-workflows#decide)

## FAQ

### How do I set up multi-level purchase approval in Odoo 20?

Create a workflow on Confirm Order with steps by amount, for example the manager and finance from $10,000 and the CFO from $50,000. Confirm Order then sends the order for approval.

### Does it need Odoo Studio or Enterprise?

No. It works on Community and on Enterprise, without Studio, and on any button of any document.

### What happens if an approved order changes?

If the total, the vendor or another field you choose changes, the approval is voided and the button asks for approval again.

## Requirements

- Odoo 20.0, Community or Enterprise (tested on both)
- Depends on: Discuss

## Installation

1. Clone the repository (`git clone -b 20.0 https://github.com/octaverse-live/approvals.git`) and add it to your addons path, or install the
   module from the [Odoo Apps store](https://apps.odoo.com/apps/modules/20.0/octaverse_approval_workflows).
2. Restart Odoo, turn on developer mode, then *Apps › Update Apps List*.
3. Search for **Octaverse Approval Workflows** and click **Activate**.

## Running the tests

```bash
odoo-bin -d <database> -i octaverse_approval_workflows --test-tags /octaverse_approval_workflows --stop-after-init
```

25 automated tests, run on Odoo 20 Community and Enterprise.

## More in this repository

- **[Octaverse Bank Change Control](../octaverse_bank_change_control/)**: Stop payments to fraudulent bank accounts: call-back verification, four eyes and a payment hold. Guide: [Vendor bank account change fraud in Odoo 20](https://octaverse.live/knowledge-hub/odoo-vendor-bank-account-change-fraud).

## Other free Odoo 20 apps by Octaverse

- [Sales and credit apps for Odoo 20](https://github.com/octaverse-live/sales): credit limits, credit holds, late-payment interest, card surcharges and quote conversion tracking.
- [Purchasing apps for Odoo 20](https://github.com/octaverse-live/purchase): competitive RFQs with bid comparison, and vendor bills recorded before the goods arrive.
- [Security and audit apps for Odoo 20](https://github.com/octaverse-live/security): a tamper-evident audit log and a security auditor with 39 checks.
- [Shipping and inventory apps for Odoo 20](https://github.com/octaverse-live/shipping): carrier rate shopping, EasyPost, dual units and offcuts, and multi-warehouse sourcing.

## Support

Questions and bug reports: open an issue in this repository or write to
[support@octaverse.live](mailto:support@octaverse.live). More Odoo guides on the [Octaverse knowledge hub](https://octaverse.live/knowledge-hub/).

## License

LGPL-3.

# Free Odoo 20 Approval and Payment Control Apps: Approval Workflows and Bank Change Control

Free, open-source Odoo 20 modules by [Octaverse](https://octaverse.live) for Community and Enterprise:
multi-level approval workflows and vendor bank account change control. Each app comes with a step-by-step guide, a video walkthrough and a free Excel worksheet on the
[Octaverse knowledge hub](https://octaverse.live/knowledge-hub/).

| App | Technical name | What it does | Step-by-step guide |
| --- | --- | --- | --- |
| [Octaverse Bank Change Control](octaverse_bank_change_control/) | `octaverse_bank_change_control` | Stop payments to fraudulent bank accounts: call-back verification, four eyes and a payment hold. | [Vendor bank account change fraud in Odoo 20](https://octaverse.live/knowledge-hub/odoo-vendor-bank-account-change-fraud) |
| [Octaverse Approval Workflows](octaverse_approval_workflows/) | `octaverse_approval_workflows` | Put any button behind approval: steps by amount, separation of duties, delegation and escalation. | [Multi-level approval workflows in Odoo 20](https://octaverse.live/knowledge-hub/odoo-approval-workflows) |

The apps are independent: install one or both.

## What each app does

### Odoo Vendor Bank Account Change Control: Stop Payment Fraud in Odoo 20

Stop payments to fraudulent bank accounts. No money goes to a new or changed bank account until someone calls the partner back on a number you already had, and a second person approves.

### Odoo Approval Workflows: Multi-Level Approval by Amount for Odoo 20

Put any button behind approval: steps by amount, separation of duties, delegation, reminders and escalation, with every decision in the chatter. Works on Odoo 20 Community, and on Enterprise without Studio.

## Installation

1. Clone the `20.0` branch and add the repository folder to your `addons_path`:
   ```bash
   git clone -b 20.0 https://github.com/octaverse-live/approvals.git
   ```
2. Restart Odoo, turn on developer mode, then *Apps › Update Apps List*.
3. Install the apps you want. Each app's README explains the setup.

## Running the tests

```bash
odoo-bin -d <database> -i <module> --test-tags /<module> --stop-after-init
```

## Other free Odoo 20 apps by Octaverse

- [Sales and credit apps for Odoo 20](https://github.com/octaverse-live/sales): credit limits, credit holds, late-payment interest, card surcharges and quote conversion tracking.
- [Purchasing apps for Odoo 20](https://github.com/octaverse-live/purchase): competitive RFQs with bid comparison, and vendor bills recorded before the goods arrive.
- [Security and audit apps for Odoo 20](https://github.com/octaverse-live/security): a tamper-evident audit log and a security auditor with 39 checks.
- [Shipping and inventory apps for Odoo 20](https://github.com/octaverse-live/shipping): carrier rate shopping, EasyPost, dual units and offcuts, and multi-warehouse sourcing.

## Support

Open an issue in this repository or write to [support@octaverse.live](mailto:support@octaverse.live).

## License

LGPL-3.

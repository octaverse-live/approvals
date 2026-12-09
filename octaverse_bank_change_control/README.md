<p align="center"><img src="static/description/banner.png" alt="Odoo Vendor Bank Account Change Control: Stop Payment Fraud in Odoo 20" width="100%"></p>

# Odoo Vendor Bank Account Change Control: Stop Payment Fraud in Odoo 20

Stop payments to fraudulent bank accounts. No money goes to a new or changed bank account until someone calls the partner back on a number you already had, and a second person approves.

Octaverse Bank Change Control is a free, open-source module by [Octaverse](https://octaverse.live) for Odoo 20 Community and Enterprise.

> **Step-by-step guide:** [vendor bank account change fraud in Odoo 20](https://octaverse.live/knowledge-hub/odoo-vendor-bank-account-change-fraud), with screenshots, a 5:34 video walkthrough and a free [Bank Detail Change Log (Excel)](https://github.com/octaverse-live/knowledge-hub/raw/refs/heads/main/Bank_Detail_Change_Log.xlsx).

## Screenshots

<p align="center"><img src="static/description/screenshots/01.jpg" alt="Odoo 20 Bank Change Control: A high-risk bank change request: old and new details, and the vendor notice" width="100%"><br><em>A high-risk bank change request: old and new details, and the vendor notice</em></p>

<p align="center"><img src="static/description/screenshots/03.jpg" alt="Odoo 20 Bank Change Control: A payment refused: the account is waiting for verification" width="100%"><br><em>A payment refused: the account is waiting for verification</em></p>

<p align="center"><img src="static/description/screenshots/04.jpg" alt="Odoo 20 Bank Change Control: A call-back refused: the number came with the request" width="100%"><br><em>A call-back refused: the number came with the request</em></p>

<p align="center"><img src="static/description/screenshots/06.jpg" alt="Odoo 20 Bank Change Control: Rejected, and the verified account put back" width="100%"><br><em>Rejected, and the verified account put back</em></p>

## Features

- **Every change is a request.** Creating a partner bank account, or changing its number, holder, bank, SWIFT code,
  clearing number, country or partner, creates a bank change request and switches Odoo's Send Money (trusted) flag
  off. Nobody can switch Send Money on by hand, not even an administrator: only an approved request does.
- **Call-back verification.** The verifier records the method, the number called, where it came from (contact on
  file, an earlier invoice, the contract, the partner's website) and who confirmed. A number from the request itself,
  or the number given in the request, is refused. So is the number on file when the partner's email or phone changed
  in the last 30 days. Outcomes: confirmed, not confirmed (raises the risk to high), no answer.
- **Four eyes.** The requester can't verify. The requester and the verifier can't approve. Above an amount owed to
  the partner (setting), two different approvers are needed. Approvers are users with Odoo's Validate Bank Account
  right.
- **Risk flags** on each request: account number used by another partner, bank in another country than the partner,
  Odoo's own phishing warnings, another change in the last 30 days, money owed on posted bills, request by email,
  contact details changed recently. Risk level low, medium or high.
- **Payment hold.** Outgoing payments to an account that isn't trusted, has a pending request, or is inside its hold
  period after approval (24 hours by default) are refused at confirmation, for every payment method, including
  checks and manual payments. A Payments on Bank Hold list shows draft payments waiting.
- **Redirected bills.** Changing the recipient bank of a posted vendor bill creates a request; the bill can't be paid
  until it's approved. Rejecting puts the previous recipient back.
- **Reject and restore.** Rejecting a change to a verified account puts the verified details back, trusted.
- **Partner notice.** The partner's contacts on file get an email that their bank details changed, with only the
  last four digits, so a real vendor can object.
- **Reports:** Bank Changes (list, pivot), Payments on Bank Hold, Payments After a Bank Change (payments within days
  of an approval).
- **Audit Log integration:** with the free Octaverse Audit Log installed, audit rules for bank accounts, requests and
  verifications are created at install.

## Install

Accounts already trusted at install stay trusted, each with an approved "Trusted before install" note, so no payment
run breaks. Your own companies' bank accounts keep Odoo's native rules.

## Configuration

*Settings › Invoicing (or Accounting) › Bank Change Control*: payment hold (hours),
notify the partner, second approver above an amount owed.

Menus: *Vendors › Bank Changes*, *Vendors › Payments on Bank Hold*, *Reporting › Management › Payments After a Bank
Change*.

## Limits

The app makes payment fraud much harder; it doesn't replace judgment on the call. Ask the person to confirm the old
account too, and never use contact details that came with the change.

## In the guide

The guide walks through a real scenario in Odoo 20. Jump to:

- [What Odoo Does](https://octaverse.live/knowledge-hub/odoo-vendor-bank-account-change-fraud#native)
- [The Control That Works](https://octaverse.live/knowledge-hub/odoo-vendor-bank-account-change-fraud#control)
- [A Request by Email](https://octaverse.live/knowledge-hub/odoo-vendor-bank-account-change-fraud#request)
- [The Payment Run Stops](https://octaverse.live/knowledge-hub/odoo-vendor-bank-account-change-fraud#hold)

## FAQ

### How do I prevent vendor bank account fraud in Odoo?

Treat every new or changed bank account as a request: verify it by calling the vendor back on a number you already had, have a second person approve it, and hold payments until then.

### Can an administrator trust a bank account by hand?

No. Only an approved bank change request switches Odoo's Send Money flag on.

### Are payments blocked for every payment method?

Yes. Outgoing payments to an untrusted or pending account are refused at confirmation, including checks and manual payments.

## Requirements

- Odoo 20.0, Community or Enterprise (tested on both)
- Depends on: Invoicing, Discuss

## Installation

1. Clone the repository (`git clone -b 20.0 https://github.com/octaverse-live/approvals.git`) and add it to your addons path, or install the
   module from the [Odoo Apps store](https://apps.odoo.com/apps/modules/20.0/octaverse_bank_change_control).
2. Restart Odoo, turn on developer mode, then *Apps › Update Apps List*.
3. Search for **Octaverse Bank Change Control** and click **Activate**.

## Running the tests

```bash
odoo-bin -d <database> -i octaverse_bank_change_control --test-tags /octaverse_bank_change_control --stop-after-init
```

20 automated tests, run on Odoo 20 Community and Enterprise.

## More in this repository

- **[Octaverse Approval Workflows](../octaverse_approval_workflows/)**: Put any button behind approval: steps by amount, separation of duties, delegation and escalation. Guide: [Multi-level approval workflows in Odoo 20](https://octaverse.live/knowledge-hub/odoo-approval-workflows).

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

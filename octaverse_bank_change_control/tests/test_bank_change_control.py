from datetime import timedelta

from odoo import Command, fields
from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.exceptions import AccessError, UserError
from odoo.tests import new_test_user, tagged


@tagged("post_install", "-at_install")
class TestBankChangeControl(AccountTestInvoicingCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ctx = {"no_reset_password": True}
        company = cls.company_data["company"]
        base = dict(company_id=company.id, company_ids=[Command.set(company.ids)], context=ctx)
        cls.requester = new_test_user(cls.env, "bc_requester", groups="account.group_account_invoice,base.group_partner_manager", **base)
        cls.verifier = new_test_user(cls.env, "bc_verifier", groups="account.group_account_invoice,base.group_partner_manager", **base)
        cls.approver = new_test_user(
            cls.env, "bc_approver", groups="account.group_account_manager,account.group_validate_bank_account,base.group_partner_manager", **base)
        cls.approver2 = new_test_user(
            cls.env, "bc_approver2", groups="account.group_account_manager,account.group_validate_bank_account,base.group_partner_manager", **base)
        cls.vendor = cls.env["res.partner"].create({
            "name": "Summit Workplace Furniture", "email": "ap@summit.example", "phone": "+1 415 555 0100",
            "country_id": cls.env.ref("base.us").id})
        cls.env["ir.config_parameter"].sudo().set_int("octaverse_bank_change.hold_hours", 0)
        cls.Request = cls.env["bank.change.request"]

    # ------------------------------------------------------------------ helpers
    def _new_bank(self, number="7702184455", partner=None, user=None, **kw):
        user = user or self.requester
        return self.env["res.partner.bank"].with_user(user).create(
            {"account_number": number, "partner_id": (partner or self.vendor).id, **kw})

    def _req(self, bank):
        return self.Request.search([("bank_id", "=", bank.id)], order="id desc", limit=1)

    def _verify(self, req, user=None, **kw):
        vals = {"request_id": req.id, "method": "callback", "phone_number": "+1 415 555 0100",
                "phone_source": "record", "contact_name": "Dana Ortiz, AP manager", "outcome": "confirmed"}
        vals.update(kw)
        wiz = self.env["bank.change.verify"].with_user(user or self.verifier).create(vals)
        return wiz.action_confirm()

    def _approve(self, req, user=None):
        return req.with_user(user or self.approver).action_approve()

    def _trusted_bank(self, number="7702184455", partner=None):
        bank = self._new_bank(number, partner)
        req = self._req(bank)
        self._verify(req)
        self._approve(req)
        return bank

    def _payment(self, bank, amount=1000.0, method_code="manual"):
        journal = self.company_data["default_journal_bank"]
        method = journal.outbound_payment_method_line_ids.filtered(lambda l: l.code == method_code)[:1]
        return self.env["account.payment"].create({
            "payment_type": "outbound", "partner_type": "supplier", "partner_id": bank.partner_id.id,
            "amount": amount, "journal_id": journal.id, "partner_bank_id": bank.id,
            "payment_method_line_id": method.id})

    def _bill(self, amount=14640.0, bank=None):
        bill = self.env["account.move"].create({
            "move_type": "in_invoice", "partner_id": self.vendor.id, "invoice_date": fields.Date.today(),
            "partner_bank_id": bank.id if bank else False,
            "invoice_line_ids": [Command.create({"name": "Desks", "quantity": 1, "price_unit": amount,
                                                 "tax_ids": [Command.clear()]})]})
        bill.action_post()
        return bill

    # ------------------------------------------------------------------ tests
    def test_new_account_needs_request(self):
        bank = self._new_bank()
        req = self._req(bank)
        self.assertFalse(bank.allow_out_payment)
        self.assertEqual(req.state, "to_verify")
        self.assertEqual(req.change_type, "new")
        self.assertEqual(bank.bank_change_status, "pending")

    def test_direct_trust_refused_even_for_validators(self):
        bank = self._new_bank()
        with self.assertRaises(UserError):
            bank.with_user(self.approver).write({"allow_out_payment": True})
        self.assertFalse(bank.with_user(self.approver).user_has_group_validate_bank_account)
        self.assertFalse(bank.allow_out_payment)

    def test_manual_payment_blocked_until_approved(self):
        bank = self._new_bank()
        pay = self._payment(bank)
        self.assertTrue(pay.bank_change_hold)
        with self.assertRaisesRegex(UserError, "on hold"):
            pay.action_post()
        req = self._req(bank)
        self._verify(req)
        self.assertEqual(req.state, "to_approve")
        self._approve(req)
        self.assertEqual(req.state, "approved")
        self.assertTrue(bank.allow_out_payment)
        pay.action_post()
        self.assertNotEqual(pay.state, "draft")

    def test_hold_period_after_approval(self):
        self.env["ir.config_parameter"].sudo().set_int("octaverse_bank_change.hold_hours", 24)
        bank = self._trusted_bank()
        self.assertEqual(bank.bank_change_status, "hold")
        pay = self._payment(bank)
        with self.assertRaisesRegex(UserError, "on hold until"):
            pay.action_post()
        bank.sudo().bank_change_hold_until = fields.Datetime.now() - timedelta(minutes=1)
        pay.action_post()
        self.assertEqual(bank.bank_change_status, "verified")

    def test_number_from_request_refused(self):
        bank = self._new_bank()
        req = self._req(bank)
        req.with_user(self.requester).phone_given = "(415) 555-0199"
        with self.assertRaisesRegex(UserError, "came with the request"):
            self._verify(req, phone_source="request")
        with self.assertRaisesRegex(UserError, "number given in the request"):
            self._verify(req, phone_number="+1 415-555-0199", phone_source="invoice")
        self.assertEqual(req.state, "to_verify")

    def test_four_eyes(self):
        bank = self._new_bank(user=self.approver)
        req = self._req(bank)
        with self.assertRaisesRegex(UserError, "someone else has to verify"):
            self._verify(req, user=self.approver)
        self._verify(req, user=self.approver2)
        with self.assertRaisesRegex(UserError, "You asked for this change"):
            self._approve(req, self.approver)
        with self.assertRaisesRegex(UserError, "You verified this change"):
            self._approve(req, self.approver2)
        with self.assertRaises(AccessError):
            self._approve(req, self.verifier)
        approver3 = new_test_user(self.env, "bc_approver3",
                                  groups="account.group_account_manager,account.group_validate_bank_account,base.group_partner_manager",
                                  company_id=self.company_data["company"].id,
                                  company_ids=[Command.set(self.company_data["company"].ids)])
        self._approve(req, approver3)
        self.assertTrue(bank.allow_out_payment)

    def test_change_to_trusted_account_untrusts_and_reject_restores(self):
        bank = self._trusted_bank()
        bank.with_user(self.requester).write({"account_number": "8830015527", "bank_name": "Meridian Digital Bank"})
        self.assertFalse(bank.allow_out_payment)
        req = self._req(bank)
        self.assertEqual(req.change_type, "changed")
        self.assertEqual(req.old_values["account_number"], "7702184455")
        self.assertIn("8830015527", req.changes_html)
        with self.assertRaisesRegex(UserError, "reason"):
            req.with_user(self.approver).action_reject()
        req.with_user(self.approver).reject_reason = "Vendor confirmed by phone they didn't change banks."
        req.with_user(self.approver).action_reject()
        self.assertEqual(bank.account_number, "7702184455")
        self.assertTrue(bank.allow_out_payment)
        self.assertEqual(req.state, "rejected")

    def test_second_change_keeps_first_snapshot(self):
        bank = self._trusted_bank()
        bank.with_user(self.requester).account_number = "8830015527"
        bank.with_user(self.requester).account_number = "8830015599"
        reqs = self.Request.search([("bank_id", "=", bank.id), ("change_type", "=", "changed")], order="id")
        self.assertEqual(reqs.mapped("state"), ["cancelled", "to_verify"])
        self.assertEqual(reqs[-1].old_values["account_number"], "7702184455")

    def test_bill_recipient_change_blocks_payment(self):
        bank = self._trusted_bank()
        bill = self._bill(bank=bank)
        new_bank = self._new_bank("8830015527")
        bill.with_user(self.requester).partner_bank_id = new_bank
        req = bill.bank_change_request_id
        self.assertEqual(req.change_type, "bill_recipient")
        self.assertTrue(bill.bank_change_blocked)
        self.assertIn("octaverse_bank_change_bill", bill._get_alerts())
        wizard = self.env["account.payment.register"].with_context(
            active_model="account.move", active_ids=bill.ids).create({})
        with self.assertRaisesRegex(UserError, "changed after posting"):
            wizard._create_payments()
        # rejecting puts the old recipient back and unblocks the bill
        req.with_user(self.approver).reject_reason = "Not requested by the vendor."
        req.with_user(self.approver).action_reject()
        self.assertEqual(bill.partner_bank_id, bank)
        self.assertFalse(bill.bank_change_blocked)
        self.env["account.payment.register"].with_context(
            active_model="account.move", active_ids=bill.ids).create({})._create_payments()
        self.assertIn(bill.payment_state, ("in_payment", "paid"))

    def test_bill_recipient_to_verified_account_goes_to_approval(self):
        bank = self._trusted_bank()
        other = self._trusted_bank("1112223334")
        bill = self._bill(bank=bank)
        bill.with_user(self.requester).partner_bank_id = other
        req = bill.bank_change_request_id
        self.assertEqual(req.state, "to_approve")
        self._approve(req)
        self.assertFalse(bill.bank_change_blocked)

    def test_shared_account_is_high_risk(self):
        other_vendor = self.env["res.partner"].create({"name": "Northwind Office Supply"})
        self._new_bank("5550001111", partner=other_vendor)
        bank = self._new_bank("5550001111")
        req = self._req(bank)
        self.assertTrue(req.flag_shared)
        self.assertEqual(req.risk_level, "high")
        self.assertIn("Northwind", req.risk_notes)

    def test_open_due_and_email_source(self):
        self._bill(amount=14640.0)
        bank = self.env["res.partner.bank"].with_user(self.requester).with_context(
            bank_change_source="email").create({"account_number": "8830015527", "partner_id": self.vendor.id})
        req = self._req(bank)
        self.assertAlmostEqual(req.open_due, 14640.0)
        self.assertTrue(req.flag_email and req.flag_open_due)
        self.assertEqual(req.risk_level, "high")

    def test_recent_contact_change_refuses_number_on_file(self):
        self.vendor.with_user(self.requester).phone = "+1 702 555 0142"
        self.env.flush_all()
        self.env.cr.flush()
        bank = self._new_bank()
        req = self._req(bank)
        self.assertTrue(req.flag_contact)
        with self.assertRaisesRegex(UserError, "contact details were changed"):
            self._verify(req, phone_number="+1 702 555 0142", phone_source="record")
        self._verify(req, phone_number="+1 415 555 0100", phone_source="invoice")
        self.assertEqual(req.state, "to_approve")

    def test_not_confirmed_raises_risk(self):
        bank = self._new_bank()
        req = self._req(bank)
        self._verify(req, outcome="not_confirmed", contact_name="Dana Ortiz")
        self.assertEqual(req.state, "to_verify")
        self.assertEqual(req.risk_level, "high")

    def test_dual_approval_above_threshold(self):
        self.env["ir.config_parameter"].sudo().set_float("octaverse_bank_change.dual_threshold", 10000.0)
        self._bill(amount=14640.0)
        bank = self._new_bank()
        req = self._req(bank)
        self._verify(req)
        self.assertTrue(req.needs_two_approvals)
        self._approve(req, self.approver)
        self.assertEqual(req.state, "to_approve")
        self.assertFalse(bank.allow_out_payment)
        with self.assertRaisesRegex(UserError, "already approved"):
            self._approve(req, self.approver)
        self._approve(req, self.approver2)
        self.assertEqual(req.state, "approved")
        self.assertTrue(bank.allow_out_payment)

    def test_partner_notice(self):
        bank = self._new_bank("8830015527")
        req = self._req(bank)
        self.assertEqual(req.notified_to, "ap@summit.example")
        mail = self.env["mail.mail"].search([("model", "=", "bank.change.request"), ("res_id", "=", req.id)])
        self.assertTrue(mail)
        self.assertIn("5527", mail.body_html)
        self.assertNotIn("8830015527", mail.body_html)

    def test_baseline_keeps_existing_trust(self):
        bank = self.env["res.partner.bank"].with_context(bank_change_skip=True, bank_change_approved=True).create(
            {"account_number": "4440001111", "partner_id": self.vendor.id, "allow_out_payment": True})
        self.assertTrue(bank.allow_out_payment)
        self.assertEqual(self.Request._create_baseline(), 1)
        self.assertEqual(self._req(bank).change_type, "baseline")
        self.assertEqual(self.Request._create_baseline(), 0)
        self._payment(bank).action_post()

    def test_company_accounts_keep_native_rules(self):
        company = self.company_data["company"]
        bank = self.env["res.partner.bank"].create({"account_number": "9990001111", "partner_id": company.partner_id.id})
        self.assertFalse(self._req(bank))
        bank.allow_out_payment = True
        self.assertTrue(bank.allow_out_payment)

    def test_report_lists_payment_after_change(self):
        bank = self._trusted_bank()
        pay = self._payment(bank, 2500.0)
        pay.action_post()
        self.env.flush_all()
        row = self.env["bank.change.payment.report"].search([("payment_id", "=", pay.id)])
        self.assertEqual(row.days_after, 0)
        self.assertAlmostEqual(row.amount, 2500.0)

    def test_buttons_through_rpc(self):
        bank = self._new_bank()
        req = self._req(bank)
        from odoo.service.model import call_kw
        action = call_kw(req.with_user(self.verifier).env["bank.change.request"], "action_verify", [req.ids], {})
        self.assertEqual(action["res_model"], "bank.change.verify")
        self._verify(req)
        call_kw(self.env["bank.change.request"].with_user(self.approver), "action_approve", [req.ids], {})
        self.assertEqual(req.state, "approved")

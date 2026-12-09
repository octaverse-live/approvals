from datetime import timedelta
from unittest import SkipTest
from unittest.mock import patch

from odoo import Command, fields
from odoo.exceptions import UserError, ValidationError
from odoo.service.model import call_kw
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestApprovalWorkflows(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if "purchase.order" not in cls.env:
            raise SkipTest("Purchase is not installed")
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True, mail_notrack=True))
        cls.company = cls.env.company
        cls.usd = cls.company.currency_id
        buyer = cls.env.ref("purchase.group_purchase_user")
        manager = cls.env.ref("purchase.group_purchase_manager")

        def user(login, name, groups):
            return cls.env["res.users"].create({
                "name": name, "login": login, "email": f"{login}@example.com",
                "company_id": cls.company.id, "company_ids": [Command.set(cls.company.ids)],
                "group_ids": [Command.set([g.id for g in groups])],
            })

        cls.nora = user("aw_nora", "Nora Buyer", [buyer])
        cls.maria = user("aw_maria", "Maria Manager", [manager])
        cls.alex = user("aw_alex", "Alex Finance", [buyer])
        cls.sam = user("aw_sam", "Sam CFO", [buyer])
        cls.dana = user("aw_dana", "Dana Delegate", [buyer])
        cls.eve = user("aw_eve", "Eve Escalation", [buyer])
        cls.vendor = cls.env["res.partner"].create({"name": "AW Vendor", "email": "vendor@example.com"})
        cls.product = cls.env["product.product"].create({"name": "AW Widget", "type": "consu"})
        Fields = cls.env["ir.model.fields"]
        cls.workflow = cls.env["approval.workflow"].create({
            "name": "POs over 10k",
            "model_id": cls.env["ir.model"]._get_id("purchase.order"),
            "method": "button_confirm",
            "button_label": "Confirm Order",
            "amount_field_id": Fields._get("purchase.order", "amount_total").id,
            "reset_field_ids": [Command.set([Fields._get("purchase.order", "amount_total").id,
                                             Fields._get("purchase.order", "partner_id").id])],
            "step_ids": [
                Command.create({"name": "Manager", "sequence": 1, "amount_from": 10000,
                                "approver_type": "users", "user_ids": [Command.set(cls.maria.ids)],
                                "reminder_hours": 24, "escalate_hours": 48, "escalate_user_id": cls.eve.id}),
                Command.create({"name": "Finance", "sequence": 2, "amount_from": 10000,
                                "approver_type": "users", "user_ids": [Command.set(cls.alex.ids)]}),
                Command.create({"name": "CFO", "sequence": 3, "amount_from": 50000,
                                "approver_type": "users", "user_ids": [Command.set(cls.sam.ids)]}),
            ],
        })
        cls.Request = cls.env["approval.workflow.request"]

    def _po(self, amount, user=None, currency=None, company=None, partner=None):
        vals = {
            "partner_id": (partner or self.vendor).id,
            "order_line": [Command.create({"product_id": self.product.id, "product_qty": 1,
                                           "price_unit": amount, "tax_ids": [Command.clear()]})],
        }
        if currency:
            vals["currency_id"] = currency.id
        if company:
            vals["company_id"] = company.id
        return self.env["purchase.order"].with_user(user or self.nora).create(vals)

    def _request(self, po):
        return self.Request.search([("res_model", "=", "purchase.order"), ("res_id", "=", po.id)],
                                   order="id desc", limit=1)

    def _confirm(self, po, user=None):
        return po.with_user(user or self.nora).button_confirm()

    # ------------------------------------------------------------------
    def test_small_order_confirms_without_approval(self):
        po = self._po(5000)
        self.assertIs(self._confirm(po), True)
        self.assertEqual(po.state, "purchase")
        self.assertFalse(self._request(po))

    def test_12k_needs_manager_then_finance(self):
        po = self._po(12000)
        result = self._confirm(po)
        self.assertEqual(result["tag"], "display_notification")
        self.assertEqual(po.state, "draft")
        req = self._request(po)
        self.assertEqual(req.state, "pending")
        self.assertEqual(req.line_ids.mapped("step_name"), ["Manager", "Finance"])
        self.assertEqual(req.current_step, "Manager")
        self.assertTrue(self.env["mail.activity"].search([("approval_request_id", "=", req.id),
                                                          ("user_id", "=", self.maria.id)]))
        # Finance can't jump the queue
        with self.assertRaises(UserError):
            req.with_user(self.alex).action_approve()
        req.with_user(self.maria).action_approve(comment="Budget OK")
        self.assertEqual(req.current_step, "Finance")
        self.assertEqual(po.state, "draft")
        self.assertFalse(self.env["mail.activity"].search([("approval_request_id", "=", req.id),
                                                           ("user_id", "=", self.maria.id)]))
        req.with_user(self.alex).action_approve()
        self.assertEqual(req.state, "approved")
        self.assertTrue(req.action_done)
        self.assertEqual(po.state, "purchase")
        bodies = " ".join(po.message_ids.mapped("body"))
        self.assertIn("Maria Manager", bodies)
        self.assertIn("ran as", bodies)

    def test_60k_also_needs_cfo(self):
        po = self._po(60000)
        self._confirm(po)
        req = self._request(po)
        self.assertEqual(req.line_ids.mapped("step_name"), ["Manager", "Finance", "CFO"])
        req.with_user(self.maria).action_approve()
        req.with_user(self.alex).action_approve()
        self.assertEqual(po.state, "draft")
        req.with_user(self.sam).action_approve()
        self.assertEqual(po.state, "purchase")

    def test_clicking_again_while_waiting_creates_no_second_request(self):
        po = self._po(12000)
        self._confirm(po)
        result = self._confirm(po)
        self.assertIn("already waiting", result["params"]["message"])
        self.assertEqual(self.Request.search_count([("res_id", "=", po.id), ("res_model", "=", "purchase.order")]), 1)

    def test_requester_cannot_approve_own_request(self):
        self.workflow.step_ids[0].user_ids = [Command.link(self.nora.id)]
        po = self._po(12000)
        self._confirm(po)
        req = self._request(po)
        self.assertNotIn(self.nora, req.line_ids[0].approver_ids)
        with self.assertRaisesRegex(UserError, "someone else"):
            req.with_user(self.nora).action_approve()

    def test_same_person_cannot_approve_two_steps(self):
        self.workflow.step_ids[1].user_ids = [Command.link(self.maria.id)]
        po = self._po(12000)
        self._confirm(po)
        req = self._request(po)
        req.with_user(self.maria).action_approve()
        with self.assertRaisesRegex(UserError, "already approved"):
            req.with_user(self.maria).action_approve()
        req.with_user(self.alex).action_approve()
        self.assertEqual(po.state, "purchase")

    def test_self_approval_when_allowed(self):
        self.workflow.allow_self_approval = True
        self.workflow.step_ids[0].user_ids = [Command.link(self.nora.id)]
        po = self._po(12000)
        self._confirm(po)
        req = self._request(po)
        req.with_user(self.nora).action_approve()
        self.assertEqual(req.current_step, "Finance")

    def test_changing_total_voids_approval(self):
        po = self._po(12000)
        self._confirm(po)
        req = self._request(po)
        req.with_user(self.maria).action_approve()
        req.with_user(self.alex).action_approve()
        self.assertEqual(req.state, "approved")
        po.with_user(self.maria).write({"order_line": [Command.update(po.order_line.id, {"price_unit": 14500})]})
        self.assertEqual(req.state, "voided")
        self.assertIn("12,000.00", req.void_reason)
        self.assertIn("14,500.00", req.void_reason)

    def test_changing_total_while_waiting_voids_and_asks_again(self):
        po = self._po(12000)
        self._confirm(po)
        req = self._request(po)
        req.with_user(self.maria).action_approve()
        po.with_user(self.nora).write({"order_line": [Command.update(po.order_line.id, {"price_unit": 60000})]})
        self.assertEqual(req.state, "voided")
        self._confirm(po)
        new = self._request(po)
        self.assertNotEqual(new, req)
        self.assertEqual(new.line_ids.mapped("step_name"), ["Manager", "Finance", "CFO"])
        self.assertEqual(po.state, "draft")

    def test_unrelated_change_keeps_approval(self):
        po = self._po(12000)
        self._confirm(po)
        req = self._request(po)
        po.with_user(self.nora).write({"partner_ref": "REF-1"})
        self.assertEqual(req.state, "pending")

    def test_delegation_shows_both_names_and_ends(self):
        today = fields.Date.context_today(self.env.user)
        delegation = self.env["approval.workflow.delegation"].with_user(self.maria).create({
            "delegate_id": self.dana.id, "date_from": today, "date_to": today + timedelta(days=5)})
        po = self._po(12000)
        self._confirm(po)
        req = self._request(po)
        self.assertTrue(self.env["mail.activity"].search([("approval_request_id", "=", req.id),
                                                          ("user_id", "=", self.dana.id)]))
        self.assertIn(self.dana, req.access_user_ids)
        self.assertTrue(req.with_user(self.dana).can_decide)
        self.assertIn(req, self.Request.with_user(self.dana).search([("can_decide", "=", True)]))
        req.with_user(self.dana).action_approve()
        line = req.line_ids[0]
        self.assertEqual(line.decided_by_id, self.dana)
        self.assertEqual(line.on_behalf_of_id, self.maria)
        self.assertIn("on behalf of Maria Manager", " ".join(po.message_ids.mapped("body")))
        # Ended delegation: Dana can no longer act for Maria
        delegation.write({"date_from": today - timedelta(days=10), "date_to": today - timedelta(days=1)})
        po2 = self._po(12000)
        self._confirm(po2)
        req2 = self._request(po2)
        with self.assertRaises(UserError):
            req2.with_user(self.dana).action_approve()

    def test_reminder_then_escalation(self):
        po = self._po(12000)
        self._confirm(po)
        req = self._request(po)
        line = req.line_ids[0]
        self.assertTrue(req.deadline)
        line.pending_since = fields.Datetime.now() - timedelta(hours=25)
        self.Request._cron_reminders()
        self.assertTrue(line.reminded_on)
        self.assertFalse(line.escalated_on)
        line.pending_since = fields.Datetime.now() - timedelta(hours=49)
        self.Request._cron_reminders()
        self.assertTrue(line.escalated_on)
        self.assertIn(self.eve, line.approver_ids)
        self.assertIn("escalated to", " ".join(po.message_ids.mapped("body")))
        req.with_user(self.eve).action_approve()
        self.assertEqual(req.current_step, "Finance")

    def test_overdue_filter(self):
        po = self._po(12000)
        self._confirm(po)
        req = self._request(po)
        self.assertNotIn(req, self.Request.search([("is_overdue", "=", True)]))
        req.deadline = fields.Datetime.now() - timedelta(hours=1)
        self.assertIn(req, self.Request.search([("is_overdue", "=", True)]))
        self.assertNotIn(req, self.Request.search([("is_overdue", "=", False)]))

    def test_bulk_approval_runs_each_action_once(self):
        self.workflow.step_ids.filtered(lambda s: s.name != "Manager").write({"amount_from": 10 ** 9})
        orders = self.env["purchase.order"]
        for _i in range(50):
            orders |= self._po(12000)
        orders.with_user(self.nora).button_confirm()
        self.assertEqual(set(orders.mapped("state")), {"draft"})
        requests = self.Request.search([("res_model", "=", "purchase.order"), ("res_id", "in", orders.ids)])
        self.assertEqual(len(requests), 50)
        mine = self.Request.with_user(self.maria).search([("can_decide", "=", True), ("id", "in", requests.ids)])
        self.assertEqual(len(mine), 50)
        mine.action_approve()
        self.assertEqual(set(orders.mapped("state")), {"purchase"})
        self.assertTrue(all(requests.mapped("action_done")))
        for po in orders:
            ran = po.message_ids.filtered(lambda m: "ran as" in (m.body or ""))
            self.assertEqual(len(ran), 1)

    def test_rpc_call_is_intercepted(self):
        po = self._po(12000)
        result = call_kw(self.env["purchase.order"].with_user(self.nora), "button_confirm", [[po.id]], {})
        self.assertEqual(result["tag"], "display_notification")
        self.assertEqual(po.state, "draft")
        self.assertEqual(self._request(po).state, "pending")

    def test_reject_needs_reason_then_new_request(self):
        po = self._po(12000)
        self._confirm(po)
        req = self._request(po)
        with self.assertRaises(UserError):
            req.with_user(self.maria).action_reject("  ")
        wizard = self.env["approval.workflow.reject"].with_user(self.maria).create({
            "request_ids": [Command.set(req.ids)], "reason": "Get a second quote"})
        wizard.action_confirm()
        self.assertEqual(req.state, "rejected")
        self.assertEqual(req.rejected_by_id, self.maria)
        self.assertEqual(po.state, "draft")
        self.assertIn("Get a second quote", " ".join(po.message_ids.mapped("body")))
        self._confirm(po)
        self.assertNotEqual(self._request(po), req)

    def test_multi_currency_amount_converted(self):
        eur = self.env.ref("base.EUR")
        if eur == self.usd:
            eur = self.env.ref("base.USD")
        eur.active = True
        self.env["res.currency.rate"].search([("currency_id", "in", (eur | self.usd).ids)]).unlink()
        self.env["res.currency.rate"].create({"currency_id": eur.id, "rate": 0.8, "name": "2020-01-01",
                                              "company_id": self.company.id})
        po = self._po(9000, currency=eur)  # 9,000 / 0.8 = 11,250 in company currency
        self._confirm(po)
        req = self._request(po)
        self.assertEqual(req.state, "pending")
        self.assertAlmostEqual(req.amount_company, 11250, places=0)
        small = self._po(7000, currency=eur)  # 8,750
        self._confirm(small)
        self.assertEqual(small.state, "purchase")

    def test_workflow_for_other_company_does_not_apply(self):
        other = self.env["res.company"].create({"name": "AW Other Co"})
        self.workflow.company_id = other
        po = self._po(12000)
        self._confirm(po)
        self.assertEqual(po.state, "purchase")

    def test_parallel_steps_and_two_approvals(self):
        self.workflow.step_ids.filtered(lambda s: s.name == "Finance").write({"sequence": 1})
        self.workflow.step_ids.filtered(lambda s: s.name == "CFO").write({
            "sequence": 2, "amount_from": 10000, "user_ids": [Command.set((self.sam | self.dana | self.eve).ids)],
            "min_approvals": 2})
        po = self._po(12000)
        self._confirm(po)
        req = self._request(po)
        pending = req.line_ids.filtered(lambda l: l.state == "pending")
        self.assertEqual(set(pending.mapped("step_name")), {"Manager", "Finance"})
        req.with_user(self.alex).action_approve()
        req.with_user(self.maria).action_approve()
        self.assertEqual(len(req.line_ids.filtered(lambda l: l.state == "pending")), 2)
        req.with_user(self.sam).action_approve()
        self.assertEqual(po.state, "draft")
        with self.assertRaises(UserError):
            req.with_user(self.sam).action_approve()
        req.with_user(self.eve).action_approve()
        self.assertEqual(po.state, "purchase")

    def test_failed_action_is_reported_and_can_run_again(self):
        po = self._po(12000)
        self._confirm(po)
        req = self._request(po)
        req.with_user(self.maria).action_approve()
        with patch.object(type(self.env["purchase.order"]), "_confirmation_error_message",
                          lambda self: "Vendor is blocked"):
            req.with_user(self.alex).action_approve()
        self.assertEqual(req.state, "approved")
        self.assertFalse(req.action_done)
        self.assertIn("Vendor is blocked", req.action_error)
        self.assertEqual(po.state, "draft")
        with self.assertRaises(UserError):
            req.with_user(self.sam).action_run_now()
        req.with_user(self.nora).action_run_now()
        self.assertTrue(req.action_done)
        self.assertEqual(po.state, "purchase")

    def test_banner_status_and_view(self):
        po = self._po(12000)
        status = self.Request.with_user(self.nora).get_record_status("purchase.order", po.id)
        self.assertEqual(status["state"], "preview")
        self.assertEqual([s["name"] for s in status["steps"]], ["Manager", "Finance"])
        self._confirm(po)
        status = self.Request.with_user(self.maria).get_record_status("purchase.order", po.id)
        self.assertEqual(status["state"], "pending")
        self.assertTrue(status["can_decide"])
        status = self.Request.with_user(self.nora).get_record_status("purchase.order", po.id)
        self.assertFalse(status["can_decide"])
        arch = self.env["purchase.order"].get_views([(False, "form")])["views"]["form"]["arch"]
        self.assertIn("approval_banner", arch)

    def test_requester_sees_request_others_do_not(self):
        po = self._po(12000)
        self._confirm(po)
        req = self._request(po)
        self.assertTrue(self.Request.with_user(self.nora).search([("id", "=", req.id)]))
        self.assertTrue(self.Request.with_user(self.maria).search([("id", "=", req.id)]))
        self.assertFalse(self.Request.with_user(self.sam).search([("id", "=", req.id)]))

    def test_cancel_by_requester(self):
        po = self._po(12000)
        self._confirm(po)
        req = self._request(po)
        req.with_user(self.nora).action_cancel()
        self.assertEqual(req.state, "cancelled")
        self.assertFalse(self.env["mail.activity"].search([("approval_request_id", "=", req.id)]))

    def test_invalid_method_and_unconfigured_step_refused(self):
        with self.assertRaises(ValidationError):
            self.workflow.copy({"method": "write"})
        with self.assertRaises(ValidationError):
            self.workflow.copy({"method": "no_such_button"})
        with self.assertRaises(ValidationError):
            self.workflow.step_ids[0].user_ids = [Command.clear()]
            self.workflow.step_ids[0].flush_recordset()
            self.workflow._check_steps()

    def test_templates_installed_inactive(self):
        self.env["approval.workflow"].with_context(active_test=False).search(
            [("template_key", "!=", False)]).unlink()
        created = self.env["approval.workflow"]._install_templates()
        self.assertIn("purchase_order", created.mapped("template_key"))
        self.assertFalse(any(created.mapped("active")))
        po_tpl = created.filtered(lambda w: w.template_key == "purchase_order")
        with self.assertRaises(ValidationError):
            po_tpl.active = True  # the CFO step has no users yet
        self.assertFalse(self.env["approval.workflow"]._install_templates())

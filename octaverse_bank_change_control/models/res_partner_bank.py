from odoo import _, api, fields, models
from odoo.addons.base.models.res_partner_bank import sanitize_account_number
from odoo.exceptions import UserError

from .bank_change_request import PENDING

TEXT_FIELDS = ("holder_name", "bank_name", "bank_bic", "clearing_number")


class ResPartnerBank(models.Model):
    _inherit = "res.partner.bank"

    bank_change_request_ids = fields.One2many("bank.change.request", "bank_id", string="Bank Change Requests")
    bank_change_count = fields.Integer(compute="_compute_bank_change")
    bank_change_pending_id = fields.Many2one("bank.change.request", compute="_compute_bank_change",
                                             string="Pending Request")
    bank_change_status = fields.Selection([
        ("verified", "Verified"),
        ("hold", "Verified, payment hold"),
        ("pending", "Waiting for verification"),
        ("unverified", "Not verified"),
        ("own", "Company account"),
    ], compute="_compute_bank_change", string="Verification")
    bank_change_hold_until = fields.Datetime("Payment Hold Until", readonly=True, copy=False)
    bank_last_verified_on = fields.Datetime("Last Verified", readonly=True, copy=False)
    bank_last_verified_by = fields.Many2one("res.users", "Verified By", readonly=True, copy=False)

    # ------------------------------------------------------------------ helpers
    def _bank_change_is_own(self):
        """Accounts of the database's own companies stay under Odoo's native rules."""
        self.ensure_one()
        own = self.env.cr.cache.get("octaverse_bank_own_partners")
        if own is None:
            own = set(self.env["res.company"].sudo().with_context(active_test=False).search([]).partner_id.ids)
            self.env.cr.cache["octaverse_bank_own_partners"] = own
        return not self.partner_id or self.partner_id.commercial_partner_id.id in own or self.partner_id.id in own

    @api.depends_context("uid")
    def _compute_bank_change(self):
        now = fields.Datetime.now()
        reqs = self.env["bank.change.request"].sudo().search(
            [("bank_id", "in", self.ids), ("state", "in", PENDING), ("change_type", "!=", "bill_recipient")])
        pending = {r.bank_id.id: r for r in reqs.sorted("id")}
        counts = dict(self.env["bank.change.request"].sudo()._read_group(
            [("bank_id", "in", self.ids)], ["bank_id"], ["__count"]))
        for bank in self:
            bank.bank_change_count = counts.get(bank._origin, 0) if bank._origin else 0
            bank.bank_change_pending_id = pending.get(bank._origin.id)
            if not bank._origin or bank._bank_change_is_own():
                bank.bank_change_status = "own" if bank._origin else "unverified"
            elif bank.bank_change_pending_id:
                bank.bank_change_status = "pending"
            elif not bank.allow_out_payment:
                bank.bank_change_status = "unverified"
            elif bank.bank_change_hold_until and bank.bank_change_hold_until > now:
                bank.bank_change_status = "hold"
            else:
                bank.bank_change_status = "verified"

    def _bank_change_block_reason(self):
        """Why money can't go to this account now, or False."""
        self.ensure_one()
        if self._bank_change_is_own():
            return False
        if self.bank_change_pending_id:
            req = self.bank_change_pending_id
            if req.state == "to_approve":
                return _("bank change %s is waiting for approval", req.name)
            return _("bank change %s is waiting for verification by call-back", req.name)
        if not self.allow_out_payment:
            return _("the account hasn't been verified and approved")
        if self.bank_change_hold_until and self.bank_change_hold_until > fields.Datetime.now():
            local = fields.Datetime.context_timestamp(self, self.bank_change_hold_until)
            return _("it was approved recently and is on hold until %s", local.strftime("%b %d, %Y %I:%M %p"))
        return False

    def _compute_lock_trust_fields(self):
        # Odoo locks a trusted account's number; here a change is allowed and goes through a bank change request
        super()._compute_lock_trust_fields()
        for bank in self:
            if bank.lock_trust_fields and bank._origin and not bank._bank_change_is_own():
                bank.lock_trust_fields = False

    def _user_can_trust(self):
        ok = super()._user_can_trust()
        if not ok or self.env.context.get("bank_change_approved") or self._bank_change_is_own():
            return ok
        return False

    # ------------------------------------------------------------------ CRUD
    @api.model_create_multi
    def create(self, vals_list):
        banks = super().create(vals_list)
        if not self.env.context.get("bank_change_skip"):
            for bank in banks:
                if not bank._bank_change_is_own() and not bank.allow_out_payment:
                    self.env["bank.change.request"]._create_for_bank(bank, "new")
        return banks

    def _bank_change_differs(self, vals):
        self.ensure_one()
        if "account_number" in vals and sanitize_account_number(vals["account_number"] or "") != (
                self.sanitized_account_number or ""):
            return True
        if "partner_id" in vals and (vals["partner_id"] or False) != self.partner_id.id:
            return True
        if "country_id" in vals and (vals["country_id"] or False) != self.country_id.id:
            return True
        return any(f in vals and (vals[f] or "") != (self[f] or "") for f in TEXT_FIELDS)

    def write(self, vals):
        ctx = self.env.context
        if ctx.get("bank_change_skip"):
            return super().write(vals)
        if vals.get("allow_out_payment") and not ctx.get("bank_change_approved"):
            if any(not b._bank_change_is_own() for b in self):
                raise UserError(_(
                    "Send Money is switched on by approving a bank change request: someone verifies the account "
                    "by calling the partner on a number you already have, then a second person approves it."))
        changed = self.browse() if ctx.get("bank_change_approved") else self.filtered(
            lambda b: b.active and not b._bank_change_is_own() and b._bank_change_differs(vals))
        snapshots = {b.id: self.env["bank.change.request"]._snapshot(b) for b in changed}
        trusted = changed.filtered("allow_out_payment")
        if trusted:
            # a changed account is no longer the one that was verified: untrust it first (Odoo locks trusted numbers)
            super(ResPartnerBank, trusted.sudo().with_context(bank_change_approved=True)).write(
                {"allow_out_payment": False, "bank_change_hold_until": False})
        res = super().write(vals)
        for bank in changed:
            old = snapshots[bank.id]
            was_trusted = bank in trusted
            self.env["bank.change.request"]._create_for_bank(bank, "changed", old=old)
            if was_trusted:
                bank.message_post(body=_("Account details changed: Send Money switched off until the change is "
                                         "verified and approved."))
        return res

    def action_bank_change_request(self):
        """Ask for verification of an account that has none pending (after a rejection, say)."""
        self.ensure_one()
        req = self.bank_change_pending_id or self.env["bank.change.request"]._create_for_bank(
            self, "new" if not self.bank_change_request_ids else "changed",
            old=self.env["bank.change.request"]._snapshot(self))
        return {"type": "ir.actions.act_window", "res_model": "bank.change.request", "res_id": req.id,
                "view_mode": "form", "target": "current"}

    def action_open_bank_changes(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window", "name": _("Bank Changes"), "res_model": "bank.change.request",
            "view_mode": "list,form", "domain": [("bank_id", "=", self.id)],
        }

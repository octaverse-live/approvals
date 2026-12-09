from odoo import _, fields, models

from .bank_change_request import PENDING


class AccountMove(models.Model):
    _inherit = "account.move"

    bank_change_request_id = fields.Many2one("bank.change.request", "Recipient Change", readonly=True, copy=False,
                                             index="btree_not_null")
    bank_change_blocked = fields.Boolean(compute="_compute_bank_change_blocked")

    def _compute_bank_change_blocked(self):
        for move in self:
            move.bank_change_blocked = move.bank_change_request_id.state in PENDING

    def write(self, vals):
        if "partner_bank_id" not in vals or self.env.context.get("bank_change_skip"):
            return super().write(vals)
        watched = self.filtered(lambda m: m.state == "posted" and m.is_purchase_document(include_receipts=True)
                                and m.partner_bank_id.id != (vals["partner_bank_id"] or False))
        previous = {m.id: m.partner_bank_id for m in watched}
        res = super().write(vals)
        if vals["partner_bank_id"]:
            Request = self.env["bank.change.request"]
            for move in watched:
                req = Request._create_for_bank(move.partner_bank_id, "bill_recipient", move=move,
                                               previous=previous[move.id])
                move.sudo().with_context(bank_change_skip=True).bank_change_request_id = req
                move.message_post(body=_(
                    "Recipient bank changed after posting, from %(old)s to %(new)s. The bill can't be paid until "
                    "bank change %(req)s is approved.",
                    old=previous[move.id].account_number or _("none"), new=move.partner_bank_id.account_number,
                    req=req.name))
        return res

    def _get_alerts(self):
        alerts = super()._get_alerts()
        if not self.is_purchase_document(include_receipts=True) or self.state == "cancel":
            return alerts
        req = self.bank_change_request_id
        if req and req.state in PENDING:
            alerts["octaverse_bank_change_bill"] = {
                "level": "danger",
                "message": _("The recipient bank was changed after posting. This bill can't be paid until bank "
                             "change %s is verified and approved.", req.name),
                "action_text": _("Open %s", req.name),
                "action_call": ("bank.change.request", "action_open_form", req.ids),
            }
        elif self.partner_bank_id and (reason := self.partner_bank_id._bank_change_block_reason()):
            pending = self.partner_bank_id.bank_change_pending_id
            alert = {"level": "warning",
                     "message": _("Payments to the recipient bank are on hold: %s.", reason)}
            if pending:
                alert.update(action_text=_("Open %s", pending.name),
                             action_call=("bank.change.request", "action_open_form", pending.ids))
            alerts["octaverse_bank_change_hold"] = alert
        return alerts

from odoo import _, fields, models
from odoo.exceptions import UserError


def _bill_block(moves):
    blocked = moves.filtered("bank_change_blocked")
    if blocked:
        move = blocked[0]
        return moves.env._("The recipient bank of %(bill)s was changed after posting; bank change %(req)s must be "
                           "approved before it is paid.", bill=move.name, req=move.bank_change_request_id.name)
    return False


class AccountPayment(models.Model):
    _inherit = "account.payment"

    bank_change_hold = fields.Boolean("Bank Hold", compute="_compute_bank_change_hold",
                                      search="_search_bank_change_hold")
    bank_change_hold_reason = fields.Char(compute="_compute_bank_change_hold")

    def _compute_bank_change_hold(self):
        for pay in self:
            reason = False
            if pay.payment_type == "outbound" and pay.state in ("draft", False):
                if pay.partner_bank_id:
                    reason = pay.partner_bank_id._bank_change_block_reason()
                reason = reason or _bill_block(pay.invoice_ids)
            pay.bank_change_hold = bool(reason)
            pay.bank_change_hold_reason = reason or False

    def _search_bank_change_hold(self, operator, value):
        if operator not in ("=", "!=") or not isinstance(value, bool):
            return NotImplemented
        drafts = self.search([("payment_type", "=", "outbound"), ("state", "=", "draft")])
        held = drafts.filtered("bank_change_hold")
        positive = (operator == "=") == value
        return [("id", "in" if positive else "not in", held.ids)]

    def action_post(self):
        for pay in self.filtered(lambda p: p.payment_type == "outbound"):
            reason = pay.partner_bank_id and pay.partner_bank_id._bank_change_block_reason()
            if reason:
                raise UserError(_("Payment to %(account)s (%(partner)s) is on hold: %(reason)s.",
                                  account=pay.partner_bank_id.account_number, partner=pay.partner_id.display_name,
                                  reason=reason))
            reason = _bill_block(pay.invoice_ids)
            if reason:
                raise UserError(reason)
        return super().action_post()


class AccountPaymentRegister(models.TransientModel):
    _inherit = "account.payment.register"

    def _create_payments(self):
        if self.payment_type == "outbound":
            reason = _bill_block(self.line_ids.move_id)
            if reason:
                raise UserError(reason)
        return super()._create_payments()

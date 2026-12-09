from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from ..models.bank_change_request import RECENT_DAYS, digits


class BankChangeVerify(models.TransientModel):
    _name = "bank.change.verify"
    _description = "Verify a Bank Change"

    request_id = fields.Many2one("bank.change.request", required=True)
    partner_id = fields.Many2one(related="request_id.partner_id")
    phones_on_file = fields.Text(compute="_compute_phones_on_file")
    method = fields.Selection(lambda s: s.env["bank.change.verification"]._fields["method"].selection,
                              required=True, default="callback")
    phone_number = fields.Char("Number Called")
    phone_source = fields.Selection(lambda s: s.env["bank.change.verification"]._fields["phone_source"].selection,
                                    string="Where the Number Came From", default="record")
    contact_name = fields.Char("Person Spoken To")
    outcome = fields.Selection(lambda s: s.env["bank.change.verification"]._fields["outcome"].selection,
                               required=True, default="confirmed")
    note = fields.Text()

    @api.depends("request_id")
    def _compute_phones_on_file(self):
        for wiz in self:
            contacts = self.env["res.partner"].search([("id", "child_of", wiz.partner_id.id), ("phone", "!=", False)])
            wiz.phones_on_file = "\n".join(f"{c.display_name}: {c.phone}" for c in contacts[:6]) or _("None on file")

    def _check(self):
        req = self.request_id
        if req.state != "to_verify":
            raise UserError(_("This request isn't waiting for verification any more."))
        if self.env.user == req.requested_by:
            raise UserError(_("You entered this change, so someone else has to verify it."))
        if self.method == "callback":
            if not digits(self.phone_number):
                raise UserError(_("Enter the number you called."))
            if self.phone_source == "request":
                raise UserError(_("Don't call a number that came with the request: if the email was sent by a "
                                  "fraudster, so was the number. Use a number you already had."))
            if req.phone_given and digits(req.phone_given)[-9:] == digits(self.phone_number)[-9:]:
                raise UserError(_("%s is the number given in the request. Call a number you already had.",
                                  self.phone_number))
            if self.phone_source == "record":
                since = fields.Datetime.now() - timedelta(days=RECENT_DAYS)
                change = req._contact_change(req.partner_id, since)
                if change:
                    raise UserError(_(
                        "The partner's contact details were changed on %(date)s by %(user)s, so the number on file "
                        "can't be trusted for this call. Use the number on an earlier invoice, the contract or the "
                        "partner's website.", date=fields.Date.to_string(change[0].date()),
                        user=change[1].name or _("someone")))
        if self.outcome == "confirmed" and not (self.contact_name or "").strip() and self.method in (
                "callback", "video", "in_person"):
            raise UserError(_("Name the person who confirmed the details."))

    def action_confirm(self):
        self.ensure_one()
        self._check()
        req = self.request_id
        ver = self.env["bank.change.verification"].sudo().create({
            "request_id": req.id, "method": self.method, "phone_number": self.phone_number,
            "phone_source": self.phone_source if self.method == "callback" else False,
            "contact_name": self.contact_name, "outcome": self.outcome, "note": self.note,
            "verified_by": self.env.user.id,
        })
        if self.outcome == "confirmed":
            req.sudo()._on_verified(ver)
        elif self.outcome == "not_confirmed":
            req.sudo().write({"risk_level": "high"})
            req.sudo().message_post(body=_(
                "%(user)s called %(phone)s: the partner did NOT confirm these details. Reject the request and warn "
                "the partner.", user=self.env.user.name, phone=self.phone_number or "-"))
        else:
            req.sudo().message_post(body=_("%(user)s called %(phone)s: no answer.", user=self.env.user.name,
                                           phone=self.phone_number or "-"))
        return {"type": "ir.actions.act_window_close"}

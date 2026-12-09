from odoo import fields, models

CONTACT_FIELDS = ("email", "phone")


class ResPartner(models.Model):
    _inherit = "res.partner"

    bank_contact_changed_on = fields.Datetime(
        "Contact Details Changed", readonly=True, copy=False, groups="account.group_account_invoice",
        help="When the email or phone of this partner or one of its contacts last changed. A call-back can't use "
             "the number on file for 30 days after such a change.")
    bank_contact_changed_by = fields.Many2one("res.users", "Contact Details Changed By", readonly=True, copy=False,
                                              groups="account.group_account_invoice")
    bank_contact_change_note = fields.Char(readonly=True, copy=False, groups="account.group_account_invoice")

    def write(self, vals):
        watched = [f for f in CONTACT_FIELDS if f in vals]
        changed = self.browse()
        notes = {}
        if watched and not self.env.context.get("install_mode"):
            for partner in self:
                diffs = [f"{partner._fields[f].string}: {partner[f] or '-'} → {vals[f] or '-'}"
                         for f in watched if (partner[f] or "") != (vals[f] or "")]
                if diffs and partner.id:
                    changed |= partner
                    notes[partner.id] = f"{partner.display_name}: " + "; ".join(diffs)
        res = super().write(vals)
        for partner in changed:
            partner.commercial_partner_id.sudo().with_context(install_mode=True, audit_skip=True, tracking_disable=True).write({
                "bank_contact_changed_on": fields.Datetime.now(), "bank_contact_changed_by": self.env.user.id,
                "bank_contact_change_note": notes[partner.id][:250]})
        return res

    bank_change_count = fields.Integer(compute="_compute_bank_change_count", groups="account.group_account_invoice")

    def _compute_bank_change_count(self):
        counts = dict(self.env["bank.change.request"].sudo()._read_group(
            [("partner_id", "in", self.commercial_partner_id.ids), ("change_type", "!=", "baseline")],
            ["partner_id"], ["__count"]))
        for partner in self:
            partner.bank_change_count = counts.get(partner.commercial_partner_id, 0)

    def action_open_bank_changes(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window", "name": self.env._("Bank Changes"), "res_model": "bank.change.request",
            "view_mode": "list,form", "domain": [("partner_id", "=", self.commercial_partner_id.id)],
            "context": {"search_default_group_state": 0},
        }

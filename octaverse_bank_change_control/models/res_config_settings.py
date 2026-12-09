from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    bank_change_hold_hours = fields.Integer(
        "Payment Hold (hours)", config_parameter="octaverse_bank_change.hold_hours", default=24,
        help="After approval, no payment goes to the account for this many hours: time for the real partner to "
             "react to the change notice. 0 = no hold.")
    bank_change_notify_partner = fields.Boolean(
        "Notify the Partner", config_parameter="octaverse_bank_change.notify_partner", default=True,
        help="Email the partner's existing contacts when their bank details change, so a real vendor can object.")
    bank_change_dual_threshold = fields.Float(
        "Second Approver Above", config_parameter="octaverse_bank_change.dual_threshold", default=0.0,
        help="When you owe the partner at least this amount, two different approvers are needed. 0 = never.")

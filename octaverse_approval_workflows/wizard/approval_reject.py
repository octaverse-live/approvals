from odoo import fields, models


class ApprovalWorkflowReject(models.TransientModel):
    _name = "approval.workflow.reject"
    _description = "Reject Approval Request"

    request_ids = fields.Many2many("approval.workflow.request", string="Requests")
    reason = fields.Text(required=True)

    def action_confirm(self):
        self.ensure_one()
        self.request_ids.action_reject(self.reason)
        return {"type": "ir.actions.act_window_close"}

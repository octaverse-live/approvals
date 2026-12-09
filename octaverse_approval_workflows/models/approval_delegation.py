from odoo import api, fields, models
from odoo.exceptions import ValidationError


class ApprovalWorkflowDelegation(models.Model):
    _name = "approval.workflow.delegation"
    _description = "Approval Delegation"
    _inherit = ["mail.thread"]
    _order = "date_from desc, id desc"

    user_id = fields.Many2one("res.users", string="Approver", required=True, default=lambda self: self.env.user,
                              domain=[("share", "=", False)], tracking=True, index=True)
    delegate_id = fields.Many2one("res.users", string="Delegate", required=True, domain=[("share", "=", False)],
                                  tracking=True, index=True)
    date_from = fields.Date("From", required=True, default=fields.Date.context_today, tracking=True)
    date_to = fields.Date("To", required=True, tracking=True)
    workflow_ids = fields.Many2many("approval.workflow", string="Workflows",
                                    help="Leave empty to delegate every workflow.")
    note = fields.Char()
    active = fields.Boolean(default=True)
    company_id = fields.Many2one("res.company", default=lambda self: self.env.company)
    status = fields.Selection([("planned", "Planned"), ("active", "Active"), ("ended", "Ended")],
                              compute="_compute_status")

    def _compute_display_name(self):
        for d in self:
            d.display_name = self.env._("%(user)s → %(delegate)s", user=d.user_id.name, delegate=d.delegate_id.name)

    def _compute_status(self):
        today = fields.Date.context_today(self)
        for d in self:
            d.status = "planned" if d.date_from > today else "ended" if d.date_to < today else "active"

    @api.constrains("user_id", "delegate_id", "date_from", "date_to")
    def _check_dates(self):
        for d in self:
            if d.user_id == d.delegate_id:
                raise ValidationError(self.env._("Choose someone else as the delegate."))
            if d.date_to < d.date_from:
                raise ValidationError(self.env._("The end date is before the start date."))

    def _covers(self, workflow):
        return not self.workflow_ids or workflow in self.workflow_ids

    @api.model
    def _active_for(self, user, workflow, any_time=False):
        """The delegation in force today for user (or any current/planned one with any_time)."""
        today = fields.Date.context_today(self)
        domain = [("user_id", "=", user.id), ("date_to", ">=", today)]
        if not any_time:
            domain.append(("date_from", "<=", today))
        for d in self.sudo().search(domain, order="date_from"):
            if d._covers(workflow):
                return d
        return self.browse()

    @api.model
    def _delegators_for(self, delegate):
        today = fields.Date.context_today(self)
        return self.sudo().search([("delegate_id", "=", delegate.id), ("date_from", "<=", today),
                                   ("date_to", ">=", today)]).user_id

    def _refresh_pending(self):
        users = self.user_id
        if not users:
            return
        Request = self.env["approval.workflow.request"].sudo()
        lines = self.env["approval.workflow.decision"].sudo().search([
            ("state", "=", "pending"), ("approver_ids", "in", users.ids)])
        for req in lines.request_id:
            req._refresh_access()
            req._schedule_activities(req.line_ids.filtered(lambda l: l.state == "pending"))
        return Request

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._refresh_pending()
        return records

    def write(self, vals):
        res = super().write(vals)
        self._refresh_pending()
        return res

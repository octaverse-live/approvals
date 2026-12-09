import json
import logging
from datetime import timedelta

from markupsafe import Markup, escape

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import format_amount, format_datetime

_logger = logging.getLogger(__name__)

LIVE = ("pending", "approved")


class ApprovalWorkflowRequest(models.Model):
    _name = "approval.workflow.request"
    _description = "Approval Request"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "id desc"
    _rec_name = "name"

    name = fields.Char(readonly=True, copy=False, default="/")
    workflow_id = fields.Many2one("approval.workflow", required=True, ondelete="restrict", index=True, readonly=True)
    company_id = fields.Many2one("res.company", required=True, readonly=True, index=True,
                                 default=lambda self: self.env.company)
    res_model = fields.Char("Model", required=True, readonly=True, index=True)
    res_id = fields.Many2oneReference("Record ID", model_field="res_model", required=True, readonly=True, index=True)
    res_name = fields.Char("Document", readonly=True)
    model_label = fields.Char(related="workflow_id.model_id.name", string="Document type")
    method = fields.Char(readonly=True)
    button_label = fields.Char(string="Action", readonly=True)
    amount = fields.Monetary(currency_field="currency_id", readonly=True)
    currency_id = fields.Many2one("res.currency", readonly=True)
    amount_company = fields.Monetary(currency_field="company_currency_id", string="Amount (company currency)",
                                     readonly=True, aggregator="sum")
    company_currency_id = fields.Many2one(related="company_id.currency_id", string="Company Currency")
    requested_by_id = fields.Many2one("res.users", string="Requested by", required=True, readonly=True, index=True)
    requested_on = fields.Datetime(readonly=True, default=fields.Datetime.now)
    state = fields.Selection([
        ("pending", "Waiting"),
        ("approved", "Approved"),
        ("rejected", "Rejected"),
        ("cancelled", "Cancelled"),
        ("voided", "Voided"),
    ], default="pending", required=True, readonly=True, index=True, tracking=True)
    level = fields.Integer(readonly=True)
    line_ids = fields.One2many("approval.workflow.decision", "request_id", string="Steps", readonly=True)
    current_step = fields.Char(compute="_compute_progress", store=True, string="Current step")
    waiting_for = fields.Char(compute="_compute_progress", store=True)
    progress = fields.Char(compute="_compute_progress", store=True, string="Progress")
    access_user_ids = fields.Many2many("res.users", "approval_request_access_rel", "request_id", "user_id",
                                       readonly=True, copy=False)
    deadline = fields.Datetime(readonly=True, help="When the current step escalates if nobody decides.")
    fingerprint = fields.Text(readonly=True, copy=False)
    decided_on = fields.Datetime(readonly=True)
    hours_to_decide = fields.Float(readonly=True, aggregator="avg", digits=(16, 1))
    reject_reason = fields.Text(readonly=True)
    rejected_by_id = fields.Many2one("res.users", readonly=True)
    void_reason = fields.Text(readonly=True)
    action_done = fields.Boolean(readonly=True, string="Action ran")
    action_done_on = fields.Datetime(readonly=True)
    action_error = fields.Text(readonly=True)
    can_decide = fields.Boolean(compute="_compute_can_decide", search="_search_can_decide")
    decide_hint = fields.Char(compute="_compute_can_decide")
    is_overdue = fields.Boolean(compute="_compute_is_overdue", search="_search_is_overdue")

    # ------------------------------------------------------------------
    # Computes
    # ------------------------------------------------------------------
    @api.depends("line_ids.state", "line_ids.approver_ids", "state", "level")
    def _compute_progress(self):
        for req in self:
            lines = req.line_ids
            done = len(lines.filtered(lambda l: l.state == "approved"))
            req.progress = f"{done}/{len(lines)}"
            current = lines.filtered(lambda l: l.state == "pending")
            if req.state == "pending" and current:
                req.current_step = ", ".join(dict.fromkeys(current.mapped("step_name")))
                req.waiting_for = ", ".join(current.approver_ids.mapped("name"))
            else:
                req.current_step = False
                req.waiting_for = False

    def _compute_can_decide(self):
        for req in self:
            line, _behalf, reason = req._line_for(self.env.user)
            req.can_decide = bool(line)
            req.decide_hint = reason or False

    @staticmethod
    def _bool_operand(operator, value):
        """Normalise a boolean search ('=', '!=', 'in', 'not in') to True/False, or None if not supported."""
        if operator == "=":
            return bool(value)
        if operator == "!=":
            return not bool(value)
        if operator in ("in", "not in"):
            values = {bool(v) for v in value}
            if len(values) != 1:
                return None
            truth = values.pop()
            return truth if operator == "in" else not truth
        return None

    def _search_can_decide(self, operator, value):
        positive = self._bool_operand(operator, value)
        if positive is None:
            return NotImplemented
        user = self.env.user
        delegators = self.env["approval.workflow.delegation"].sudo()._delegators_for(user)
        lines = self.env["approval.workflow.decision"].sudo().search([
            ("state", "=", "pending"), ("approver_ids", "in", (user | delegators).ids)])
        ids = [r.id for r in lines.request_id if r._line_for(user)[0]]
        return [("id", "in" if positive else "not in", ids)]

    def _compute_is_overdue(self):
        now = fields.Datetime.now()
        for req in self:
            req.is_overdue = req.state == "pending" and bool(req.deadline) and req.deadline < now

    def _search_is_overdue(self, operator, value):
        positive = self._bool_operand(operator, value)
        if positive is None:
            return NotImplemented
        domain = [("state", "=", "pending"), ("deadline", "!=", False), ("deadline", "<", fields.Datetime.now())]
        if positive:
            return domain
        return ["|", "|", ("state", "!=", "pending"), ("deadline", "=", False),
                ("deadline", ">=", fields.Datetime.now())]

    # ------------------------------------------------------------------
    # Creation from the intercepted button
    # ------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", "/") == "/":
                vals["name"] = "/"
        records = super().create(vals_list)
        for rec in records:
            rec.name = "APR-%05d" % rec.id
        return records

    def _record(self):
        self.ensure_one()
        if self.res_model not in self.env:
            return None
        return self.env[self.res_model].browse(self.res_id).exists()

    @api.model
    def _get_or_create(self, workflow, record, method):
        """Return (request, created) if record must wait, or (False, False) if it may go ahead."""
        fingerprint = workflow._fingerprint(record)
        live = self.search([("workflow_id", "=", workflow.id), ("res_model", "=", record._name),
                            ("res_id", "=", record.id), ("state", "in", LIVE)], order="id desc")
        for req in live:
            if req.fingerprint and req.fingerprint != fingerprint:
                req._void(fingerprint)
        live = live.filtered(lambda r: r.state in LIVE)
        approved = live.filtered(lambda r: r.state == "approved")
        if approved:
            return False, False
        pending = live.filtered(lambda r: r.state == "pending")
        if pending:
            return pending[0], False
        steps = workflow._steps_for(record)
        if not steps:
            return False, False
        requester = self.env.user
        amount, currency, amount_company, _ccy = workflow._amounts(record)
        req = self.create({
            "workflow_id": workflow.id,
            "company_id": workflow._record_company(record).id,
            "res_model": record._name,
            "res_id": record.id,
            "res_name": record.display_name,
            "method": method,
            "button_label": workflow.button_label or method,
            "amount": amount,
            "currency_id": currency.id,
            "amount_company": amount_company,
            "requested_by_id": requester.id,
            "fingerprint": fingerprint,
        })
        lines = []
        for step in steps:
            for slot in range(step.min_approvals):
                lines.append({"request_id": req.id, "step_id": step.id, "step_name": step.name,
                              "level": step.sequence, "slot": slot + 1, "state": "waiting"})
        self.env["approval.workflow.decision"].create(lines)
        req._post_on_record(req._requested_message(steps))
        req.message_post(body=req._requested_message(steps), author_id=requester.partner_id.id)
        req._activate_next_level()
        return req, True

    def _requested_message(self, steps):
        self.ensure_one()
        levels = {}
        for step in steps.sorted(lambda s: (s.sequence, s.id)):
            levels.setdefault(step.sequence, []).append(step.name)
        chain = self.env._(", then ").join(" + ".join(names) for names in levels.values())
        amount = format_amount(self.env, self.amount, self.currency_id) if self.amount else ""
        return Markup("%s <b>%s</b>%s. %s: %s.") % (
            self.env._("Approval requested before"), self.button_label,
            Markup(" (%s)") % amount if amount else "",
            self.env._("Steps"), chain)

    @api.model
    def _waiting_notification(self, waiting):
        lines = []
        for record, req, created in waiting:
            who = req.waiting_for or self.env._("an approver")
            if created:
                lines.append(self.env._("%(doc)s needs approval before %(button)s. %(req)s was sent to %(who)s.",
                                        doc=record.display_name, button=req.button_label, req=req.name, who=who))
            else:
                lines.append(self.env._("%(doc)s is already waiting for approval (%(req)s, %(step)s: %(who)s).",
                                        doc=record.display_name, req=req.name, step=req.current_step, who=who))
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": self.env._("Sent for approval"),
                "message": "\n".join(lines),
                "type": "warning",
                "sticky": False,
                "next": {"type": "ir.actions.client", "tag": "soft_reload"},
            },
        }

    # ------------------------------------------------------------------
    # Levels, approvers, activities
    # ------------------------------------------------------------------
    def _activate_next_level(self):
        self.ensure_one()
        waiting = self.line_ids.filtered(lambda l: l.state == "waiting")
        if not waiting:
            self._finish_approved()
            return
        level = min(waiting.mapped("level"))
        record = self._record()
        now = fields.Datetime.now()
        lines = waiting.filtered(lambda l: l.level == level)
        for line in lines:
            approvers = line.step_id._approvers(record, self.requested_by_id) if line.step_id and record \
                else self.env["res.users"]
            if not approvers:
                approvers = self.env.ref("octaverse_approval_workflows.group_approval_manager").sudo().all_user_ids \
                    .filtered(lambda u: u.active and not u.share) - self.requested_by_id
                if not approvers:
                    approvers = self.env.ref("base.user_admin", raise_if_not_found=False) or self.env["res.users"]
            line.write({"state": "pending", "approver_ids": [(6, 0, approvers.ids)], "pending_since": now})
        hours = [h for h in lines.mapped(lambda l: l.step_id.escalate_hours or l.step_id.reminder_hours) if h]
        self.write({"level": level, "deadline": now + timedelta(hours=min(hours)) if hours else False})
        self._refresh_access()
        self._schedule_activities(lines)
        self._notify_approvers(lines)

    def _assignees(self, users):
        """Users who actually get the to-do: a person on delegation is replaced by their delegate."""
        Delegation = self.env["approval.workflow.delegation"].sudo()
        result = self.env["res.users"]
        for user in users:
            delegation = Delegation._active_for(user, self.workflow_id)
            result |= delegation.delegate_id if delegation else user
        return result

    def _activity_target(self):
        record = self._record()
        if record is not None and record and "activity_ids" in record._fields:
            return record
        return self

    def _schedule_activities(self, lines):
        self.ensure_one()
        target = self._activity_target().sudo()
        act_type = self.env.ref("octaverse_approval_workflows.mail_activity_type_approval", raise_if_not_found=False)
        users = self._assignees(lines.approver_ids) - self.requested_by_id.filtered(
            lambda u: not self.workflow_id.allow_self_approval)
        model_id = self.env["ir.model"]._get_id(target._name)
        Activity = self.env["mail.activity"].sudo()
        for user in users:
            if Activity.search_count([("res_model", "=", target._name), ("res_id", "=", target.id),
                                      ("user_id", "=", user.id), ("approval_request_id", "=", self.id)]):
                continue
            Activity.create({
                "res_model_id": model_id, "res_id": target.id, "user_id": user.id,
                "activity_type_id": act_type.id if act_type else False,
                "summary": self.env._("Approve: %(doc)s (%(step)s)", doc=self.res_name,
                                      step=", ".join(dict.fromkeys(lines.mapped("step_name")))),
                "note": self.env._("%(req)s · %(button)s requested by %(who)s",
                                   req=self.name, button=self.button_label, who=self.requested_by_id.name),
                "date_deadline": fields.Date.context_today(self),
                "approval_request_id": self.id,
            })

    def _clear_activities(self, users=None):
        domain = [("approval_request_id", "in", self.ids)]
        if users is not None:
            domain.append(("user_id", "in", users.ids))
        self.env["mail.activity"].sudo().search(domain).unlink()

    def _notify_approvers(self, lines, reminder=False, extra_users=None):
        self.ensure_one()
        users = extra_users if extra_users is not None else self._assignees(lines.approver_ids)
        partners = users.partner_id
        if not partners:
            return
        amount = format_amount(self.env, self.amount, self.currency_id) if self.amount else ""
        intro = self.env._("Reminder: this is still waiting for you.") if reminder else \
            self.env._("Your approval is needed.")
        body = Markup(
            "<p>%s</p><p><b>%s</b> · %s%s<br/>%s: %s<br/>%s: %s</p>"
        ) % (intro, self.res_name, self.button_label, Markup(" · %s") % amount if amount else "",
             self.env._("Step"), ", ".join(dict.fromkeys(lines.mapped("step_name"))),
             self.env._("Requested by"), self.requested_by_id.name)
        subject = (self.env._("Reminder: approve %s") if reminder else self.env._("Approve %s")) % self.res_name
        self.sudo().message_notify(partner_ids=partners.ids, subject=subject, body=body,
                                   email_layout_xmlid="mail.mail_notification_layout_with_responsible_signature")

    def _refresh_access(self):
        Delegation = self.env["approval.workflow.delegation"].sudo()
        for req in self:
            users = req.requested_by_id | req.line_ids.approver_ids | req.line_ids.decided_by_id
            for user in req.line_ids.filtered(lambda l: l.state == "pending").approver_ids:
                delegation = Delegation._active_for(user, req.workflow_id, any_time=True)
                users |= delegation.delegate_id
            req.sudo().access_user_ids = [(6, 0, users.ids)]

    # ------------------------------------------------------------------
    # Deciding
    # ------------------------------------------------------------------
    def _line_for(self, user):
        """Return (line, on_behalf_of, reason): the pending line user can decide now, or why not."""
        self.ensure_one()
        no = self.env["approval.workflow.decision"]
        if self.state != "pending":
            return no, False, self.env._("This request is no longer waiting.")
        if user == self.requested_by_id and not self.workflow_id.allow_self_approval:
            return no, False, self.env._("You asked for this approval, so someone else must give it.")
        decided = self.line_ids.filtered(lambda l: l.state == "approved")
        if user in (decided.decided_by_id | decided.on_behalf_of_id):
            step = decided.filtered(lambda l: user in (l.decided_by_id | l.on_behalf_of_id))[:1].step_name
            return no, False, self.env._("You already approved “%s”. Another person must approve the next step.", step)
        pending = self.line_ids.filtered(lambda l: l.state == "pending").sorted(lambda l: (l.level, l.slot, l.id))
        for line in pending:
            if user in line.approver_ids:
                return line, False, False
        Delegation = self.env["approval.workflow.delegation"].sudo()
        for line in pending:
            for approver in line.approver_ids:
                if approver in (decided.decided_by_id | decided.on_behalf_of_id):
                    continue
                delegation = Delegation._active_for(approver, self.workflow_id)
                if delegation and delegation.delegate_id == user:
                    return line, approver, False
        names = ", ".join(pending.approver_ids.mapped("name"))
        return no, False, self.env._("Waiting for %s.", names) if names else self.env._("No step is waiting.")

    def action_approve(self, comment=False):
        user = self.env.user
        results = []
        for req in self:
            line, behalf, reason = req._line_for(user)
            if not line:
                raise UserError(self.env._("You can't approve %(req)s: %(reason)s", req=req.name, reason=reason))
            req.sudo()._approve_line(line, user, behalf, comment)
            results.append(req)
        return True

    def _approve_line(self, line, user, behalf, comment):
        self.ensure_one()
        line = line.sudo()
        now = fields.Datetime.now()
        line.write({"state": "approved", "decided_by_id": user.id, "on_behalf_of_id": behalf.id if behalf else False,
                    "decided_on": now, "comment": comment or False})
        self._clear_activities(user | (behalf or self.env["res.users"]))
        same_level = self.line_ids.filtered(lambda l: l.level == line.level)
        total = len(self.line_ids)
        done = len(self.line_ids.filtered(lambda l: l.state == "approved"))
        behalf_txt = (" " + self.env._("on behalf of %s", behalf.name)) if behalf else ""
        msg = Markup("%s <b>%s</b>%s (%s %s/%s)%s") % (
            user.name, self.env._("approved"), behalf_txt, line.step_name, done, total,
            Markup(": <i>%s</i>") % comment if comment else "")
        self._post_on_record(msg, author=user)
        self.message_post(body=msg, author_id=user.partner_id.id)
        if all(l.state == "approved" for l in same_level):
            self._clear_activities()
            self._activate_next_level()

    def _finish_approved(self):
        self.ensure_one()
        now = fields.Datetime.now()
        self.write({"state": "approved", "decided_on": now, "deadline": False,
                    "hours_to_decide": (now - self.requested_on).total_seconds() / 3600.0})
        self._clear_activities()
        self._run_action()

    def _run_action(self):
        self.ensure_one()
        record = self._record()
        if not record:
            self.action_error = self.env._("The document no longer exists.")
            return False
        requester = self.requested_by_id
        target = record.with_user(requester).with_company(self.company_id).with_context(
            approval_request_id=self.id)
        try:
            with self.env.cr.savepoint():
                getattr(target, self.method)()
                target.env.flush_all()
        except Exception as e:  # noqa: BLE001 - report anything the button raised
            _logger.info("Approval %s: %s.%s failed: %s", self.name, self.res_model, self.method, e)
            error = getattr(e, "args", [str(e)])[0] if getattr(e, "args", None) else str(e)
            self.write({"action_error": str(error)})
            msg = Markup("%s <b>%s</b> %s: %s") % (
                self.env._("Approved, but"), self.button_label, self.env._("couldn't run"), error)
            self._post_on_record(msg)
            self.message_post(body=msg, partner_ids=requester.partner_id.ids)
            return False
        self.write({"action_done": True, "action_done_on": fields.Datetime.now(), "action_error": False})
        msg = Markup("%s <b>%s</b> %s %s.") % (
            self.env._("All approvals received."), self.button_label, self.env._("ran as"), requester.name)
        self._post_on_record(msg)
        self.message_post(body=msg, partner_ids=requester.partner_id.ids)
        return True

    def action_run_now(self):
        for req in self:
            if req.state != "approved" or req.action_done:
                raise UserError(self.env._("%s isn't waiting to run.", req.name))
            if self.env.user != req.requested_by_id and not self.env.user.has_group(
                    "octaverse_approval_workflows.group_approval_manager"):
                raise AccessError(self.env._("Only the requester or an approval manager can run it."))
            req.sudo()._run_action()
        return True

    def action_reject(self, reason):
        user = self.env.user
        if not (reason or "").strip():
            raise UserError(self.env._("Give a reason for rejecting."))
        for req in self:
            line, behalf, why = req._line_for(user)
            if not line:
                raise UserError(self.env._("You can't reject %(req)s: %(reason)s", req=req.name, reason=why))
            req.sudo()._reject(line, user, behalf, reason.strip())
        return True

    def _reject(self, line, user, behalf, reason):
        line = line.sudo()
        now = fields.Datetime.now()
        line.write({"state": "rejected", "decided_by_id": user.id,
                    "on_behalf_of_id": behalf.id if behalf else False, "decided_on": now, "comment": reason})
        (self.line_ids - line).filtered(lambda l: l.state in ("waiting", "pending")).write({"state": "cancelled"})
        self.write({"state": "rejected", "rejected_by_id": user.id, "reject_reason": reason, "decided_on": now,
                    "deadline": False, "hours_to_decide": (now - self.requested_on).total_seconds() / 3600.0})
        self._clear_activities()
        behalf_txt = (" " + self.env._("on behalf of %s", behalf.name)) if behalf else ""
        msg = Markup("%s <b>%s</b>%s (%s): <i>%s</i>") % (
            user.name, self.env._("rejected"), behalf_txt, line.step_name, reason)
        self._post_on_record(msg, author=user, partners=self.requested_by_id.partner_id)
        self.message_post(body=msg, author_id=user.partner_id.id, partner_ids=self.requested_by_id.partner_id.ids)

    def action_reject_wizard(self):
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Reject"),
            "res_model": "approval.workflow.reject",
            "view_mode": "form",
            "target": "new",
            "context": {"default_request_ids": [(6, 0, self.ids)]},
        }

    def action_cancel(self):
        for req in self:
            if req.state != "pending":
                continue
            if self.env.user != req.requested_by_id and not self.env.user.has_group(
                    "octaverse_approval_workflows.group_approval_manager"):
                raise AccessError(self.env._("Only the requester or an approval manager can cancel %s.", req.name))
            req = req.sudo()
            req.line_ids.filtered(lambda l: l.state in ("waiting", "pending")).write({"state": "cancelled"})
            req.write({"state": "cancelled", "deadline": False})
            req._clear_activities()
            msg = Markup("%s %s.") % (self.env.user.name, self.env._("cancelled the approval request"))
            req._post_on_record(msg)
            req.message_post(body=msg)
        return True

    def _void(self, new_fingerprint):
        """A reset field changed: the approval no longer stands."""
        for req in self:
            try:
                old = json.loads(req.fingerprint or "{}")
                new = json.loads(new_fingerprint or "{}")
            except ValueError:
                old, new = {}, {}
            changes = []
            for key, (raw, shown, label) in new.items():
                if key in old and old[key][0] != raw:
                    changes.append(self.env._("%(field)s changed from %(old)s to %(new)s",
                                              field=label, old=old[key][1] or "—", new=shown or "—"))
            reason = "; ".join(changes) or self.env._("The document changed")
            req.line_ids.filtered(lambda l: l.state in ("waiting", "pending")).write({"state": "cancelled"})
            was = req.state
            req.write({"state": "voided", "void_reason": reason, "deadline": False})
            req._clear_activities()
            msg = Markup("%s %s: %s. %s") % (
                self.env._("Approval") if was == "approved" else self.env._("Approval request"),
                Markup("<b>%s</b>") % self.env._("voided"), reason,
                self.env._("%s will ask for approval again.", req.button_label))
            req._post_on_record(msg)
            req.message_post(body=msg, partner_ids=req.requested_by_id.partner_id.ids)

    @api.model
    def _check_void_records(self, records):
        """Called after a write on a watched model: void approvals whose fingerprint changed."""
        live = self.sudo().search([("res_model", "=", records._name), ("res_id", "in", records.ids),
                                   ("state", "in", LIVE)])
        for req in live:
            if not req.workflow_id.reset_field_ids and not req.workflow_id.amount_field_id:
                continue
            record = records.browse(req.res_id).sudo()
            new = req.workflow_id._fingerprint(record)
            if req.fingerprint and new != req.fingerprint:
                req._void(new)

    def _post_on_record(self, body, author=None, partners=None):
        self.ensure_one()
        record = self._record()
        if not record or not hasattr(record, "_message_log"):
            return
        author = author or self.env.user
        link = Markup(' <a href="/odoo/action-octaverse_approval_workflows.action_approval_request_all/%s">%s</a>') % (
            self.id, self.name)
        kwargs = {"body": body + link, "author_id": author.partner_id.id,
                  "subtype_xmlid": "mail.mt_comment" if partners else "mail.mt_note"}
        if partners:
            kwargs["partner_ids"] = partners.ids
        record.sudo().with_context(mail_post_autofollow=False).message_post(**kwargs)

    # ------------------------------------------------------------------
    # Reminders and escalation (cron)
    # ------------------------------------------------------------------
    @api.model
    def _cron_reminders(self):
        now = fields.Datetime.now()
        lines = self.env["approval.workflow.decision"].sudo().search([
            ("state", "=", "pending"), ("request_id.state", "=", "pending")])
        for line in lines:
            step, req = line.step_id, line.request_id
            if not step or not line.pending_since:
                continue
            age = (now - line.pending_since).total_seconds() / 3600.0
            if step.escalate_hours and age >= step.escalate_hours and not line.escalated_on:
                extra = step._escalation_users() - req.requested_by_id - line.approver_ids
                line.escalated_on = now
                if extra:
                    line.approver_ids = [(4, u.id) for u in extra]
                    req._refresh_access()
                    req._schedule_activities(line)
                    req._notify_approvers(line, reminder=True, extra_users=extra)
                    msg = Markup("%s <b>%s</b> %s %s.") % (
                        line.step_name, self.env._("escalated to"), ", ".join(extra.mapped("name")),
                        self.env._("after %s hours without a decision", step.escalate_hours))
                else:
                    msg = Markup("%s: %s") % (line.step_name, self.env._(
                        "no decision after %s hours, and nobody to escalate to.", step.escalate_hours))
                req._post_on_record(msg)
                req.message_post(body=msg)
            elif step.reminder_hours and age >= step.reminder_hours and not line.reminded_on:
                line.reminded_on = now
                req._notify_approvers(line, reminder=True)
                req.message_post(body=Markup("%s %s.") % (
                    self.env._("Reminder sent to"), ", ".join(req._assignees(line.approver_ids).mapped("name"))))

    # ------------------------------------------------------------------
    # Banner on the document
    # ------------------------------------------------------------------
    @api.model
    def get_record_status(self, res_model, res_id):
        if res_model not in self.env or not res_id:
            return False
        record = self.env[res_model].browse(res_id).exists()
        if not record:
            return False
        record.check_access("read")
        req = self.sudo().search([("res_model", "=", res_model), ("res_id", "=", res_id)], limit=1, order="id desc")
        if not req or req.state == "cancelled":
            return self._preview_status(record)
        steps = []
        Delegation = self.env["approval.workflow.delegation"].sudo()
        for line in req.line_ids.sorted(lambda l: (l.level, l.slot, l.id)):
            if line.state == "approved":
                who = line.decided_by_id.name
                if line.on_behalf_of_id:
                    who = self.env._("%(user)s for %(other)s", user=who, other=line.on_behalf_of_id.name)
                when = format_datetime(self.env, line.decided_on, dt_format="MMM d, h:mm a")
            elif line.state == "rejected":
                who, when = line.decided_by_id.name, format_datetime(self.env, line.decided_on, dt_format="MMM d")
            else:
                if line.state == "pending":
                    names = []
                    for approver in line.approver_ids:
                        delegation = Delegation._active_for(approver, req.workflow_id)
                        names.append(self.env._("%(user)s, delegated to %(delegate)s", user=approver.name,
                                                delegate=delegation.delegate_id.name) if delegation else approver.name)
                    who = ", ".join(names)
                else:
                    who = line.step_id.approver_summary or ""
                when = False
            steps.append({"name": line.step_name, "state": line.state, "who": who, "when": when})
        line, _behalf, hint = req.sudo(False)._line_for(self.env.user) if req.state == "pending" else (None, 0, "")
        amount = format_amount(self.env, req.amount, req.currency_id) if req.amount else ""
        return {
            "id": req.id, "name": req.name, "state": req.state, "button": req.button_label, "amount": amount,
            "requested_by": req.requested_by_id.name,
            "requested_on": format_datetime(self.env, req.requested_on, dt_format="MMM d, h:mm a"),
            "steps": steps, "current": req.current_step or "", "waiting_for": req.waiting_for or "",
            "can_decide": bool(line), "hint": hint or "",
            "reject_reason": req.reject_reason or "", "rejected_by": req.rejected_by_id.name or "",
            "void_reason": req.void_reason or "", "action_done": req.action_done,
            "action_error": req.action_error or "",
            "is_requester": req.requested_by_id == self.env.user,
        }

    @api.model
    def _preview_status(self, record):
        workflows = self.env["approval.workflow"].sudo().search([("model_name", "=", record._name)])
        if not workflows:
            return False
        wf = workflows._match(record)
        if not wf:
            return False
        steps = wf._steps_for(record)
        if not steps:
            return False
        return {
            "id": False, "state": "preview", "button": wf.button_label or wf.method,
            "steps": [{"name": s.name, "state": "waiting", "who": s.approver_summary, "when": False}
                      for s in steps.sorted(lambda s: (s.sequence, s.id))],
        }

    def action_open_document(self):
        self.ensure_one()
        record = self._record()
        if not record:
            raise UserError(self.env._("The document no longer exists."))
        return {"type": "ir.actions.act_window", "res_model": self.res_model, "res_id": self.res_id,
                "view_mode": "form", "views": [(False, "form")], "target": "current"}


class ApprovalWorkflowDecision(models.Model):
    _name = "approval.workflow.decision"
    _description = "Approval Step Decision"
    _order = "request_id desc, level, slot, id"

    request_id = fields.Many2one("approval.workflow.request", required=True, ondelete="cascade", index=True)
    workflow_id = fields.Many2one(related="request_id.workflow_id", store=True)
    company_id = fields.Many2one(related="request_id.company_id", store=True)
    step_id = fields.Many2one("approval.workflow.step", string="Workflow step", ondelete="set null")
    step_name = fields.Char("Step", required=True)
    level = fields.Integer()
    slot = fields.Integer(default=1)
    state = fields.Selection([
        ("waiting", "Not started"),
        ("pending", "Waiting"),
        ("approved", "Approved"),
        ("rejected", "Rejected"),
        ("cancelled", "Cancelled"),
    ], default="waiting", required=True, index=True)
    approver_ids = fields.Many2many("res.users", "approval_decision_user_rel", "decision_id", "user_id",
                                    string="Approvers")
    decided_by_id = fields.Many2one("res.users", string="Decided by")
    on_behalf_of_id = fields.Many2one("res.users", string="On behalf of")
    decided_on = fields.Datetime()
    comment = fields.Text()
    pending_since = fields.Datetime()
    reminded_on = fields.Datetime()
    escalated_on = fields.Datetime()
    hours_to_decide = fields.Float(compute="_compute_hours", store=True, aggregator="avg", digits=(16, 1))

    @api.depends("decided_on", "pending_since")
    def _compute_hours(self):
        for line in self:
            if line.decided_on and line.pending_since:
                line.hours_to_decide = (line.decided_on - line.pending_since).total_seconds() / 3600.0
            else:
                line.hours_to_decide = 0.0


class MailActivity(models.Model):
    _inherit = "mail.activity"

    approval_request_id = fields.Many2one("approval.workflow.request", index="btree_not_null", ondelete="cascade")

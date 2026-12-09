import json
import logging

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.fields import Domain
from odoo.tools import format_amount
from odoo.tools.safe_eval import safe_eval

_logger = logging.getLogger(__name__)

# Methods that can never be put behind approval: they are ORM plumbing, not buttons.
FORBIDDEN_METHODS = {
    "create", "write", "unlink", "read", "search", "search_read", "search_count", "copy", "browse",
    "name_create", "web_read", "web_save", "web_search_read", "onchange", "fields_get", "get_views",
    "message_post", "message_subscribe", "activity_schedule", "action_archive", "action_unarchive",
    "toggle_active", "default_get", "read_group", "web_read_group", "export_data", "load",
}

TEMPLATES = [
    {
        "key": "purchase_order", "model": "purchase.order", "method": "button_confirm",
        "name": "Purchase orders over $10,000", "button_label": "Confirm Order",
        "amount": "amount_total", "domain": "[]", "reset": ["amount_total", "partner_id"],
        "steps": [
            ("Purchase manager", 10000, "group", "purchase.group_purchase_manager", 1),
            ("Finance", 10000, "group", "account.group_account_manager", 2),
            ("CFO", 50000, "users", None, 3),
        ],
    },
    {
        "key": "vendor_bill", "model": "account.move", "method": "action_post",
        "name": "Vendor bills over $5,000", "button_label": "Confirm",
        "amount": "amount_total", "domain": "[('move_type', 'in', ('in_invoice', 'in_refund'))]",
        "reset": ["amount_total", "partner_id", "partner_bank_id"],
        "steps": [("Accounts payable lead", 5000, "group", "account.group_account_manager", 1)],
    },
    {
        "key": "sale_discount", "model": "sale.order", "method": "action_confirm",
        "name": "Sales orders with a discount above 15%", "button_label": "Confirm",
        "amount": "amount_total", "domain": "[('order_line.discount', '>', 15)]",
        "reset": ["amount_total", "partner_id"],
        "steps": [("Sales manager", 0, "group", "sales_team.group_sale_manager", 1)],
    },
    {
        "key": "outbound_payment", "model": "account.payment", "method": "action_post",
        "name": "Outgoing payments over $25,000", "button_label": "Confirm",
        "amount": "amount", "domain": "[('payment_type', '=', 'outbound')]",
        "reset": ["amount", "partner_id", "partner_bank_id"],
        "steps": [("Finance manager", 25000, "group", "account.group_account_manager", 1)],
    },
    {
        "key": "bank_change", "model": "bank.change.request", "method": "action_approve",
        "name": "Bank account changes: second sign-off", "button_label": "Approve",
        "amount": None, "domain": "[]", "reset": ["account_number", "bank_id"],
        "steps": [("Controller", 0, "group", "account.group_account_manager", 1)],
    },
]


class ApprovalWorkflow(models.Model):
    _name = "approval.workflow"
    _description = "Approval Workflow"
    _inherit = ["mail.thread"]
    _order = "sequence, id"

    name = fields.Char(required=True, tracking=True)
    active = fields.Boolean(default=True, tracking=True)
    sequence = fields.Integer(default=10)
    company_id = fields.Many2one("res.company", help="Leave empty to apply to every company.", tracking=True)
    model_id = fields.Many2one("ir.model", string="Document", required=True, ondelete="cascade",
                               domain=[("transient", "=", False)], tracking=True)
    model_name = fields.Char(related="model_id.model", store=True, index=True, string="Model")
    method = fields.Char(string="Button method", required=True, tracking=True,
                         help="Technical name of the button's method, such as button_confirm or action_post. "
                         "Turn on developer mode and hover over a button to see it.")
    button_label = fields.Char(string="Button", help="The button's label, as users see it, e.g. Confirm Order.")
    domain = fields.Char(string="Applies to", default="[]", tracking=True,
                         help="Only documents matching this filter need approval.")
    amount_field_id = fields.Many2one(
        "ir.model.fields", string="Amount field", ondelete="set null",
        domain="[('model_id', '=', model_id), ('ttype', 'in', ('monetary', 'float'))]",
        help="The amount used to choose the steps. It's converted to the company currency.")
    reset_field_ids = fields.Many2many(
        "ir.model.fields", "approval_workflow_reset_field_rel", "workflow_id", "field_id",
        string="Changes that void approval", domain="[('model_id', '=', model_id), ('store', '=', True)]",
        help="If one of these fields changes after approval, the approval is voided and the button asks again.")
    allow_self_approval = fields.Boolean(
        help="Allow the person who clicked the button to approve their own request. Off by default.")
    step_ids = fields.One2many("approval.workflow.step", "workflow_id", string="Steps", copy=True)
    request_ids = fields.One2many("approval.workflow.request", "workflow_id")
    request_count = fields.Integer(compute="_compute_request_count")
    pending_count = fields.Integer(compute="_compute_request_count")
    template_key = fields.Char(readonly=True, copy=False)
    note = fields.Text()

    @api.depends("request_ids.state")
    def _compute_request_count(self):
        groups = self.env["approval.workflow.request"]._read_group(
            [("workflow_id", "in", self.ids)], ["workflow_id", "state"], ["__count"])
        totals, pending = {}, {}
        for wf, state, count in groups:
            totals[wf.id] = totals.get(wf.id, 0) + count
            if state == "pending":
                pending[wf.id] = count
        for wf in self:
            wf.request_count = totals.get(wf.id, 0)
            wf.pending_count = pending.get(wf.id, 0)

    @api.constrains("method", "model_id")
    def _check_method(self):
        for wf in self:
            if not wf.model_name or not wf.method:
                continue
            name = wf.method.strip()
            if name.startswith("_") or name in FORBIDDEN_METHODS:
                raise ValidationError(self.env._("“%s” can't be put behind approval. Choose a button method.", name))
            Model = self.env.get(wf.model_name)
            if Model is None or not callable(getattr(type(Model), name, None)):
                raise ValidationError(self.env._("%(model)s has no method called “%(method)s”.",
                                                 model=wf.model_id.name, method=name))

    @api.constrains("domain", "model_id")
    def _check_domain(self):
        for wf in self:
            if wf.model_name and wf.model_name in self.env:
                try:
                    self.env[wf.model_name].search_count(wf._eval_domain(), limit=1)
                except Exception as e:
                    raise ValidationError(self.env._("The filter isn't valid: %s", e)) from e

    @api.constrains("active", "step_ids")
    def _check_steps(self):
        for wf in self.filtered("active"):
            if not wf.step_ids:
                raise ValidationError(self.env._("Add at least one step to “%s” before turning it on.", wf.name))
            for step in wf.step_ids:
                step._check_configured()

    def _eval_domain(self):
        self.ensure_one()
        return Domain(safe_eval(self.domain or "[]", {"uid": self.env.uid, "user": self.env.user}))

    # ------------------------------------------------------------------
    # Matching a record
    # ------------------------------------------------------------------
    def _record_company(self, record):
        if "company_id" in record._fields and record.company_id:
            return record.company_id
        return self.env.company

    def _match(self, record):
        """Return the first workflow of self that applies to record."""
        for wf in self:
            if wf.company_id and wf.company_id != wf._record_company(record):
                continue
            if record.filtered_domain(list(wf._eval_domain())):
                return wf
        return self.browse()

    def _amounts(self, record):
        """(amount, currency, amount in company currency, company currency)."""
        self.ensure_one()
        company = self._record_company(record)
        ccy = company.currency_id
        if not self.amount_field_id or self.amount_field_id.name not in record._fields:
            return 0.0, ccy, 0.0, ccy
        fname = self.amount_field_id.name
        field = record._fields[fname]
        amount = record[fname] or 0.0
        currency = ccy
        cfield = getattr(field, "currency_field", None) or ("currency_id" if "currency_id" in record._fields else None)
        if cfield and cfield in record._fields and record[cfield]:
            currency = record[cfield]
        amount_company = currency._convert(abs(amount), ccy, company, fields.Date.context_today(self)) \
            if currency != ccy else abs(amount)
        return amount, currency, amount_company, ccy

    def _steps_for(self, record):
        self.ensure_one()
        amount_company = self._amounts(record)[2]
        if not self.amount_field_id:
            return self.step_ids
        return self.step_ids.filtered(lambda s: amount_company >= s.amount_from)

    def _fingerprint(self, record):
        """Values of the fields that void an approval when they change."""
        self.ensure_one()
        data = {}
        fields_ = self.reset_field_ids | self.amount_field_id
        for f in fields_:
            if f.name not in record._fields:
                continue
            field = record._fields[f.name]
            value = record[f.name]
            if field.type == "many2one":
                raw, shown = value.id, value.display_name or ""
            elif field.type in ("one2many", "many2many"):
                raw, shown = sorted(value.ids), ", ".join(value.mapped("display_name"))[:120]
            elif field.type == "monetary":
                cfield = field.get_currency_field(record) if hasattr(field, "get_currency_field") else field.currency_field
                currency = record[cfield] if cfield and cfield in record._fields else self.env.company.currency_id
                raw = currency.round(value or 0.0) if currency else round(value or 0.0, 2)
                shown = format_amount(self.env, value or 0.0, currency) if currency else str(value)
            elif field.type == "float":
                raw, shown = round(value or 0.0, 4), str(value)
            elif field.type == "selection":
                raw = value
                shown = dict(field._description_selection(self.env)).get(value, value or "")
            else:
                raw, shown = (value if isinstance(value, (int, bool)) else str(value or "")), str(value or "")
            data[f.name] = [raw, str(shown), f.field_description]
        return json.dumps(data, sort_keys=True, default=str)

    # ------------------------------------------------------------------
    # Intercepting the button
    # ------------------------------------------------------------------
    @api.model
    def _approval_intercept(self, records, method, origin, args, kwargs):
        ctx = records.env.context
        if (not records or records.env.su or ctx.get("approval_bypass") or ctx.get("install_mode")
                or ctx.get("import_file") or "approval.workflow" not in records.env):
            return origin(records, *args, **kwargs)
        workflows = self.sudo().search([("model_name", "=", records._name), ("method", "=", method)])
        if not workflows:
            return origin(records, *args, **kwargs)
        Request = self.env["approval.workflow.request"].sudo()
        allowed = records.browse()
        waiting = []
        for record in records:
            wf = workflows._match(record)
            if not wf:
                allowed |= record
                continue
            request, created = Request._get_or_create(wf, record, method)
            if request:
                waiting.append((record, request, created))
            else:
                allowed |= record
        result = origin(allowed, *args, **kwargs) if allowed else True
        if not waiting:
            return result
        return Request._waiting_notification(waiting)

    # ------------------------------------------------------------------
    # Registry patching (same approach as base_automation)
    # ------------------------------------------------------------------
    def _register_hook(self):
        super()._register_hook()
        registry = self.env.registry
        self._unpatch()
        patched = set()
        watch = set()
        try:
            workflows = self.sudo().with_context(active_test=True).search([])
        except Exception:  # table not there yet during install
            return
        for wf in workflows:
            Model = self.env.get(wf.model_name)
            method = (wf.method or "").strip()
            if Model is None or not method or method in FORBIDDEN_METHODS or method.startswith("_"):
                continue
            watch.add(wf.model_name)
            key = (wf.model_name, method)
            if key in patched:
                continue
            ModelClass = registry[wf.model_name]
            origin = getattr(ModelClass, method, None)
            if not callable(origin):
                _logger.warning("Approval workflow %s: %s has no method %s", wf.id, wf.model_name, method)
                continue
            setattr(ModelClass, method, self._make_wrapper(method, origin))
            patched.add(key)
        registry._approval_patched = patched
        registry._approval_watch = frozenset(watch)

    def _unregister_hook(self):
        self._unpatch()
        super()._unregister_hook()

    def _unpatch(self):
        registry = self.env.registry
        for model_name, method in getattr(registry, "_approval_patched", set()):
            ModelClass = registry.get(model_name)
            if ModelClass is not None and getattr(getattr(ModelClass, method, None), "_approval_wrapper", False):
                try:
                    delattr(ModelClass, method)
                except AttributeError:
                    pass
        registry._approval_patched = set()
        registry._approval_watch = frozenset()

    @staticmethod
    def _make_wrapper(method, origin):
        def wrapper(self, *args, **kwargs):
            return self.env["approval.workflow"]._approval_intercept(self, method, origin, args, kwargs)
        wrapper.__name__ = method
        wrapper.__doc__ = getattr(origin, "__doc__", None)
        wrapper.origin = origin
        wrapper._approval_wrapper = True
        return wrapper

    def _update_registry(self):
        if self.env.registry.ready and not self.env.context.get("import_file"):
            self.env.transaction.will_change_registry()
            self._unregister_hook()
            self._register_hook()
            self.env.transaction.invalidate_ormcache("templates")

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        self._update_registry()
        return records

    def write(self, vals):
        res = super().write(vals)
        if set(vals) & {"active", "model_id", "method", "amount_field_id", "reset_field_ids", "company_id"}:
            self._update_registry()
        return res

    def unlink(self):
        res = super().unlink()
        self._update_registry()
        return res

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------
    def action_open_requests(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id("octaverse_approval_workflows.action_approval_request_all")
        action["domain"] = [("workflow_id", "=", self.id)]
        action["context"] = {"search_default_pending": 0}
        return action

    @api.model
    def _install_templates(self):
        """Create the ready-made workflows (inactive) for the apps that are installed."""
        created = self.browse()
        for tpl in TEMPLATES:
            if tpl["model"] not in self.env:
                continue
            if self.with_context(active_test=False).search_count([("template_key", "=", tpl["key"])]):
                continue
            model = self.env["ir.model"]._get(tpl["model"])
            Fields = self.env["ir.model.fields"]

            def field(name):
                return Fields._get(tpl["model"], name) if name and name in self.env[tpl["model"]]._fields else Fields

            steps = []
            for name, amount, kind, group_xmlid, seq in tpl["steps"]:
                vals = {"name": name, "amount_from": amount, "approver_type": kind, "sequence": seq}
                if kind == "group":
                    group = self.env.ref(group_xmlid, raise_if_not_found=False)
                    if not group:
                        vals["approver_type"] = "users"
                    else:
                        vals["group_id"] = group.id
                steps.append((0, 0, vals))
            created |= self.create({
                "name": tpl["name"], "active": False, "template_key": tpl["key"], "model_id": model.id,
                "method": tpl["method"], "button_label": tpl["button_label"], "domain": tpl["domain"],
                "amount_field_id": field(tpl["amount"]).id or False,
                "reset_field_ids": [(6, 0, [f.id for f in (field(n) for n in tpl["reset"]) if f])],
                "step_ids": steps,
                "note": self.env._("Ready-made template. Check the steps and approvers, then turn it on."),
            })
        return created

    def action_install_templates(self):
        created = self._install_templates()
        return {
            "type": "ir.actions.client", "tag": "display_notification",
            "params": {
                "type": "success" if created else "info",
                "message": self.env._("%s templates added (turned off).", len(created)) if created
                else self.env._("All templates for your installed apps are already there."),
                "next": {"type": "ir.actions.client", "tag": "soft_reload"},
            },
        }


class ApprovalWorkflowStep(models.Model):
    _name = "approval.workflow.step"
    _description = "Approval Step"
    _order = "sequence, id"

    workflow_id = fields.Many2one("approval.workflow", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(string="Level", default=1,
                              help="Steps run in order of level. Steps with the same level run in parallel.")
    name = fields.Char(required=True)
    company_currency_id = fields.Many2one("res.currency", compute="_compute_company_currency")
    amount_from = fields.Monetary(currency_field="company_currency_id",
                                  help="This step applies when the amount is at least this much (company currency).")
    approver_type = fields.Selection([
        ("users", "Specific users"),
        ("group", "A group"),
        ("field", "A user on the document"),
        ("requester_manager", "The requester's manager"),
    ], default="users", required=True)
    user_ids = fields.Many2many("res.users", "approval_step_user_rel", "step_id", "user_id", string="Approvers",
                                domain=[("share", "=", False)])
    group_id = fields.Many2one("res.groups", string="Approver group")
    model_id = fields.Many2one(related="workflow_id.model_id")
    user_field_id = fields.Many2one(
        "ir.model.fields", string="User field", ondelete="set null",
        domain="[('model_id', '=', model_id), ('ttype', '=', 'many2one'), ('relation', '=', 'res.users')]")
    min_approvals = fields.Integer(default=1, string="Approvals needed")
    reminder_hours = fields.Integer(string="Remind after (h)", default=24)
    escalate_hours = fields.Integer(string="Escalate after (h)", default=48)
    escalate_user_id = fields.Many2one("res.users", string="Escalate to", domain=[("share", "=", False)])
    escalate_group_id = fields.Many2one("res.groups", string="Escalate to group")
    approver_summary = fields.Char(compute="_compute_approver_summary", string="Who approves")

    @api.depends("workflow_id.company_id")
    def _compute_company_currency(self):
        for step in self:
            step.company_currency_id = (step.workflow_id.company_id or self.env.company).currency_id

    @api.depends("approver_type", "user_ids", "group_id", "user_field_id", "min_approvals")
    def _compute_approver_summary(self):
        for step in self:
            if step.approver_type == "users":
                text = ", ".join(step.user_ids.mapped("name"))
            elif step.approver_type == "group":
                text = step.group_id.display_name or ""
            elif step.approver_type == "field":
                text = step.user_field_id.field_description or ""
            else:
                text = self.env._("Requester's manager")
            if step.min_approvals > 1:
                text = self.env._("%(n)s of %(who)s", n=step.min_approvals, who=text)
            step.approver_summary = text

    @api.constrains("min_approvals")
    def _check_min(self):
        for step in self:
            if step.min_approvals < 1:
                raise ValidationError(self.env._("A step needs at least one approval."))

    def _check_configured(self):
        for step in self:
            missing = (step.approver_type == "users" and not step.user_ids) or \
                (step.approver_type == "group" and not step.group_id) or \
                (step.approver_type == "field" and not step.user_field_id)
            if missing:
                raise ValidationError(self.env._("Step “%(step)s” of “%(wf)s” has no approvers yet.",
                                                 step=step.name, wf=step.workflow_id.name))

    def _approvers(self, record, requester):
        """Users who may approve this step for record (before delegation)."""
        self.ensure_one()
        users = self.env["res.users"]
        if self.approver_type == "users":
            users = self.user_ids
        elif self.approver_type == "group":
            users = self.group_id.sudo().all_user_ids
        elif self.approver_type == "field" and self.user_field_id.name in record._fields:
            users = record.sudo()[self.user_field_id.name]
        elif self.approver_type == "requester_manager" and "hr.employee" in self.env:
            employee = self.env["hr.employee"].sudo().search([("user_id", "=", requester.id)], limit=1)
            users = employee.parent_id.user_id
        users = users.filtered(lambda u: u.active and not u.share)
        if not self.workflow_id.allow_self_approval:
            users -= requester
        return users

    def _escalation_users(self):
        self.ensure_one()
        users = self.escalate_user_id | self.escalate_group_id.sudo().all_user_ids
        return users.filtered(lambda u: u.active and not u.share)

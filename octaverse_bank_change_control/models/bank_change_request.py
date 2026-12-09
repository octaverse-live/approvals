import logging
import re
from datetime import timedelta

from markupsafe import Markup, escape

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

_logger = logging.getLogger(__name__)

PENDING = ("to_verify", "to_approve")
WATCHED = ("account_number", "holder_name", "bank_name", "bank_bic", "clearing_number", "partner_id", "country_id")
RECENT_DAYS = 30


def digits(number):
    return re.sub(r"\D", "", number or "")


class BankChangeRequest(models.Model):
    _name = "bank.change.request"
    _description = "Bank Change Request"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "id desc"
    _check_company_auto = True

    name = fields.Char(readonly=True, copy=False, default="/")
    partner_id = fields.Many2one("res.partner", string="Partner", required=True, index=True, readonly=True,
                                 tracking=True)
    bank_id = fields.Many2one("res.partner.bank", string="Bank Account", index=True, readonly=True,
                              ondelete="set null", context={"active_test": False})
    account_number = fields.Char(string="Account Number", readonly=True,
                                 help="The account number when the request was made.")
    change_type = fields.Selection([
        ("new", "New account"),
        ("changed", "Account details changed"),
        ("bill_recipient", "Bill recipient changed"),
        ("baseline", "Trusted before install"),
    ], required=True, readonly=True, tracking=True)
    old_values = fields.Json(readonly=True, copy=False)
    new_values = fields.Json(readonly=True, copy=False)
    changes_html = fields.Html(compute="_compute_changes_html", sanitize=False, string="Changes")
    source = fields.Selection([
        ("email", "Email"), ("letter", "Letter"), ("portal", "Vendor portal"), ("phone", "Phone call"),
        ("internal", "Internal (our own data entry)"), ("import", "Import"),
    ], default="internal", required=True, tracking=True,
        help="How the new details reached you. Requests by email are the most common route for fraud.")
    phone_given = fields.Char(
        "Phone Given in the Request",
        help="A phone number that came with the request (in the email or letter). It can't be used for the call-back.")
    note = fields.Text()
    requested_by = fields.Many2one("res.users", required=True, readonly=True, default=lambda s: s.env.user,
                                   tracking=True)
    requested_on = fields.Datetime(required=True, readonly=True, default=fields.Datetime.now)
    state = fields.Selection([
        ("to_verify", "To Verify"),
        ("to_approve", "To Approve"),
        ("approved", "Approved"),
        ("rejected", "Rejected"),
        ("cancelled", "Cancelled"),
    ], default="to_verify", required=True, readonly=True, tracking=True, index=True)
    verification_ids = fields.One2many("bank.change.verification", "request_id", readonly=True)
    verified_by = fields.Many2one("res.users", compute="_compute_verified", store=True)
    verified_on = fields.Datetime(compute="_compute_verified", store=True)
    needs_two_approvals = fields.Boolean(compute="_compute_needs_two_approvals")
    approver_id = fields.Many2one("res.users", "Approved By", readonly=True, tracking=True)
    approved_on = fields.Datetime(readonly=True)
    approver2_id = fields.Many2one("res.users", "Second Approver", readonly=True, tracking=True)
    approved2_on = fields.Datetime(readonly=True)
    reject_reason = fields.Text("Reason", tracking=True)
    rejected_by = fields.Many2one("res.users", readonly=True)
    move_id = fields.Many2one("account.move", "Vendor Bill", readonly=True, index="btree_not_null")
    previous_bank_id = fields.Many2one("res.partner.bank", "Previous Recipient", readonly=True,
                                       context={"active_test": False})
    open_due = fields.Monetary("Open Amount Due", currency_field="currency_id", readonly=True,
                               help="What you owe this partner on posted, unpaid bills when the request was made.")
    currency_id = fields.Many2one(related="company_id.currency_id")
    company_id = fields.Many2one("res.company", required=True, default=lambda s: s.env.company, readonly=True)
    flag_shared = fields.Boolean("Account used by another partner", readonly=True)
    flag_country = fields.Boolean("Bank country differs", readonly=True)
    flag_recent = fields.Boolean("Changed in the last 30 days", readonly=True)
    flag_open_due = fields.Boolean("Money is owed", readonly=True)
    flag_email = fields.Boolean("Requested by email", readonly=True)
    flag_contact = fields.Boolean("Contact details changed recently", readonly=True)
    risk_notes = fields.Text(readonly=True)
    risk_level = fields.Selection([("low", "Low"), ("medium", "Medium"), ("high", "High")], readonly=True,
                                  default="low", tracking=True)
    notified_to = fields.Char("Partner Notified At", readonly=True)
    hold_until = fields.Datetime(related="bank_id.bank_change_hold_until", string="Payment Hold Until")
    can_approve = fields.Boolean(compute="_compute_can_approve")

    # ------------------------------------------------------------------ computes
    @api.depends("verification_ids.outcome")
    def _compute_verified(self):
        for req in self:
            ok = req.verification_ids.filtered(lambda v: v.outcome == "confirmed")[:1]
            req.verified_by = ok.verified_by
            req.verified_on = ok.date

    def _compute_needs_two_approvals(self):
        limit = self._dual_threshold()
        for req in self:
            req.needs_two_approvals = bool(limit) and req.open_due >= limit

    @api.depends_context("uid")
    def _compute_can_approve(self):
        is_approver = self.env.user.has_group("account.group_validate_bank_account")
        for req in self:
            req.can_approve = (is_approver and req.state == "to_approve"
                               and self.env.user not in (req.requested_by | req.verified_by | req.approver_id))

    def _compute_changes_html(self):
        labels = self._labels()
        for req in self:
            old, new = req.old_values or {}, req.new_values or {}
            keys = [k for k in labels if k in old or k in new]
            if not keys:
                req.changes_html = False
                continue
            rows = []
            for k in keys:
                before, after = old.get(k) or "", new.get(k) or ""
                changed = req.change_type != "new" and before != after
                style = "font-weight:600;background:#fef3c7" if changed else ""
                rows.append(Markup(
                    "<tr><td style='padding:4px 10px;color:#64748b'>%s</td>"
                    "<td style='padding:4px 10px'>%s</td><td style='padding:4px 10px;%s'>%s</td></tr>")
                    % (labels[k], before, style, after))
            head = Markup("<tr><th style='padding:4px 10px'></th><th style='padding:4px 10px'>%s</th>"
                          "<th style='padding:4px 10px'>%s</th></tr>") % (_("Before"), _("After"))
            req.changes_html = Markup("<table class='table table-sm o_bank_change_table'>%s%s</table>") % (
                head, Markup("").join(rows))

    def _labels(self):
        return {
            "partner": _("Partner"), "account_number": _("Account Number"), "holder_name": _("Holder Name"),
            "bank_name": _("Bank"), "bank_bic": _("BIC/SWIFT"), "clearing_number": _("Clearing Number"),
            "country": _("Bank Country"), "trusted": _("Send Money"),
        }

    # ------------------------------------------------------------------ settings
    def _icp(self):
        return self.env["ir.config_parameter"].sudo()

    def _dual_threshold(self):
        return self._icp().get_float("octaverse_bank_change.dual_threshold", 0.0) or 0.0

    def _hold_hours(self):
        return max(0, self._icp().get_int("octaverse_bank_change.hold_hours", 24))

    # ------------------------------------------------------------------ creation
    @api.model
    def _snapshot(self, bank):
        if not bank:
            return {}
        return {
            "partner": bank.partner_id.display_name or "",
            "account_number": bank.account_number or "",
            "holder_name": bank.holder_name or "",
            "bank_name": bank.bank_name or "",
            "bank_bic": bank.bank_bic or "",
            "clearing_number": bank.clearing_number or "",
            "country": bank.country_id.name or "",
            "trusted": _("Yes") if bank.allow_out_payment else _("No"),
        }

    @api.model
    def _restore_vals(self, old):
        """Field values to write to put a bank account back as the snapshot shows it."""
        return {k: old.get(k) or False for k in ("account_number", "holder_name", "bank_name", "bank_bic",
                                                  "clearing_number") if k in old}

    @api.model
    def _create_for_bank(self, bank, change_type, old=None, move=None, previous=None):
        bank = bank.sudo()
        pending = self.sudo().search([("bank_id", "=", bank.id), ("state", "in", PENDING),
                                      ("change_type", "!=", "bill_recipient")])
        if change_type != "bill_recipient" and pending:
            for p in pending:
                p.state = "cancelled"
                p.message_post(body=_("Cancelled: the account was changed again before it was approved."))
            # keep the snapshot from before the first change, so a rejection restores the verified details
            first = pending.sorted("id")[0]
            if first.change_type == "new":
                change_type, old = "new", {}
            else:
                old = first.old_values or old
        vals = {
            "partner_id": bank.partner_id.commercial_partner_id.id or bank.partner_id.id,
            "bank_id": bank.id,
            "account_number": bank.account_number,
            "change_type": change_type,
            "old_values": old or {},
            "new_values": self._snapshot(bank),
            "requested_by": self.env.user.id,
            "company_id": (move.company_id if move else bank.company_id or self.env.company).id,
            "source": self.env.context.get("bank_change_source") or ("import" if self.env.context.get("import_file")
                                                                     else "internal"),
        }
        if move:
            vals.update(move_id=move.id, previous_bank_id=previous.id if previous else False,
                        old_values=self._snapshot(previous) if previous else {})
            if bank.allow_out_payment:
                vals["state"] = "to_approve"
        req = self.sudo().create(vals)
        if move and bank.allow_out_payment:
            req.message_post(body=_("The new recipient was already verified (%(when)s), so the request goes "
                                    "straight to approval.", when=bank.bank_last_verified_on or _("before install")))
        if change_type in ("new", "changed"):
            req._notify_partner()
        if req.state == "to_approve":
            req._schedule_approval()
        return req

    @api.model_create_multi
    def create(self, vals_list):
        reqs = super().create(vals_list)
        for req in reqs:
            if req.name == "/":
                req.name = "BCR-%05d" % req.id
        reqs._refresh_risk()
        return reqs

    # ------------------------------------------------------------------ risk
    def _open_due(self, partner, company):
        rows = self.env["account.move.line"].sudo()._read_group(
            [("partner_id", "child_of", partner.id), ("account_type", "=", "liability_payable"),
             ("parent_state", "=", "posted"), ("reconciled", "=", False), ("company_id", "=", company.id)],
            [], ["amount_residual:sum"])
        return max(0.0, -(rows[0][0] or 0.0)) if rows else 0.0

    def _contact_change(self, partner, since):
        """(date, user, note) when the partner's or a contact's email or phone changed since a date, else False."""
        partner = partner.sudo()
        if partner.bank_contact_changed_on and partner.bank_contact_changed_on >= since:
            return partner.bank_contact_changed_on, partner.bank_contact_changed_by, partner.bank_contact_change_note
        return False

    def _refresh_risk(self):
        since = fields.Datetime.now() - timedelta(days=RECENT_DAYS)
        for req in self:
            if req.change_type == "baseline":
                continue
            bank, partner, notes = req.bank_id.sudo(), req.partner_id, []
            vals = dict.fromkeys(("flag_shared", "flag_country", "flag_recent", "flag_open_due", "flag_email",
                                  "flag_contact"), False)
            if bank.sanitized_account_number:
                others = self.env["res.partner.bank"].sudo().search([
                    ("sanitized_account_number", "=", bank.sanitized_account_number), ("id", "!=", bank.id),
                    ("partner_id.commercial_partner_id", "!=", partner.id)])
                if others:
                    vals["flag_shared"] = True
                    notes.append(_("The same account number is on file for %s.",
                                   ", ".join(others.partner_id.commercial_partner_id.mapped("display_name"))))
            if bank.country_id and partner.country_id and bank.country_id != partner.country_id:
                vals["flag_country"] = True
                notes.append(_("The bank is in %(bank)s; the partner is in %(partner)s.",
                               bank=bank.country_id.name, partner=partner.country_id.name))
            for warning in (bank.phishing_warnings or {}).values():
                if warning.get("message"):
                    notes.append(warning["message"])
            recent = self.sudo().search_count([
                ("partner_id", "=", partner.id), ("id", "!=", req.id), ("create_date", ">=", since),
                ("change_type", "in", ("new", "changed", "bill_recipient")), ("state", "!=", "cancelled")])
            if recent:
                vals["flag_recent"] = True
                notes.append(_("Another bank change for this partner in the last 30 days.") if recent == 1 else
                             _("%s other bank changes for this partner in the last 30 days.", recent))
            due = self._open_due(partner, req.company_id)
            vals["open_due"] = due
            if due:
                vals["flag_open_due"] = True
                notes.append(_("You owe this partner %s on posted bills.",
                               req.company_id.currency_id.format(due)))
            if req.source == "email":
                vals["flag_email"] = True
                notes.append(_("The new details came by email, the usual route for this fraud."))
            change = self._contact_change(partner, since)
            if change:
                vals["flag_contact"] = True
                notes.append(_("Contact details changed on %(date)s by %(user)s (%(note)s): check them before "
                               "calling.", date=fields.Date.to_string(change[0].date()),
                               user=change[1].name or _("someone"), note=change[2] or ""))
            high = vals["flag_shared"] or vals["flag_contact"] or (vals["flag_email"] and vals["flag_open_due"])
            vals["risk_level"] = "high" if high else "medium" if any(
                vals[k] for k in vals if k.startswith("flag_")) else "low"
            vals["risk_notes"] = "\n".join(notes)
            req.sudo().write(vals)

    def action_refresh_risk(self):
        self._refresh_risk()

    # ------------------------------------------------------------------ partner notice
    def _notify_partner(self):
        if not self._icp().get_bool("octaverse_bank_change.notify_partner", True):
            return
        tmpl = self.env.ref("octaverse_bank_change_control.mail_template_bank_change_notice", raise_if_not_found=False)
        for req in self:
            contacts = self.env["res.partner"].sudo().search(
                [("id", "child_of", req.partner_id.id), ("email", "!=", False)])
            emails = sorted(set(contacts.mapped("email_normalized")) - {False})
            if not tmpl or not emails:
                continue
            tmpl.sudo().send_mail(req.id, email_values={"email_to": ",".join(emails), "recipient_ids": []})
            req.sudo().notified_to = ", ".join(emails)

    def _last4(self):
        number = (self.new_values or {}).get("account_number") or self.account_number or ""
        clean = re.sub(r"\s", "", number)
        return clean[-4:]

    # ------------------------------------------------------------------ workflow
    def _check_user(self, group, message):
        if not self.env.user.has_group(group):
            raise AccessError(message)

    def action_verify(self):
        self.ensure_one()
        if self.state != "to_verify":
            raise UserError(_("Only requests waiting for verification can be verified."))
        return {
            "type": "ir.actions.act_window",
            "res_model": "bank.change.verify",
            "view_mode": "form",
            "target": "new",
            "name": _("Verify by Call-Back"),
            "context": {"default_request_id": self.id},
        }

    def _on_verified(self, verification):
        self.state = "to_approve"
        self.message_post(body=Markup(_("Verified by %(user)s: %(method)s, %(phone)s (%(source)s), spoke to "
                                        "%(contact)s.")) % {
            "user": escape(verification.verified_by.name), "method": escape(verification._label("method")),
            "phone": escape(verification.phone_number or "-"), "source": escape(verification._label("phone_source")),
            "contact": escape(verification.contact_name or "-")})
        self._schedule_approval()

    def _schedule_approval(self):
        group = self.env.ref("account.group_validate_bank_account")
        users = group.all_user_ids.filtered(
            lambda u: u.active and not u.share and u not in (self.requested_by | self.verified_by)
            and self.company_id in u.company_ids)
        for user in users[:5]:
            self.sudo().activity_schedule("mail.mail_activity_data_todo", user_id=user.id,
                                          summary=_("Approve bank change %s", self.name))

    def action_approve(self):
        for req in self:
            req._check_user("account.group_validate_bank_account",
                            _("Only users with the Validate Bank Account right can approve bank changes."))
            if req.state != "to_approve":
                raise UserError(_("%s isn't waiting for approval.", req.name))
            user = self.env.user
            if user == req.requested_by:
                raise UserError(_("You asked for this change, so someone else has to approve it."))
            if user == req.verified_by:
                raise UserError(_("You verified this change, so someone else has to approve it."))
            now = fields.Datetime.now()
            req.activity_ids.filtered(lambda a: a.user_id == user).sudo().unlink()
            if req.needs_two_approvals and not req.approver_id:
                req.write({"approver_id": user.id, "approved_on": now})
                req.message_post(body=_("First approval. %(amount)s is owed to this partner, so a second approver "
                                        "is needed.", amount=req.currency_id.format(req.open_due)))
                continue
            if req.approver_id:
                if user == req.approver_id:
                    raise UserError(_("You already approved this change; a second person has to approve it."))
                req.write({"approver2_id": user.id, "approved2_on": now})
            else:
                req.write({"approver_id": user.id, "approved_on": now})
            req._finalize()
        return True

    def _finalize(self):
        self.ensure_one()
        now = fields.Datetime.now()
        hold = now + timedelta(hours=self._hold_hours()) if self._hold_hours() else False
        self.state = "approved"
        bank = self.bank_id.sudo().with_context(bank_change_approved=True)
        if self.change_type in ("new", "changed") and bank:
            bank.write({"allow_out_payment": True, "bank_change_hold_until": hold,
                        "bank_last_verified_on": now, "bank_last_verified_by": self.verified_by.id})
        self.activity_unlink(["mail.mail_activity_data_todo"])
        if hold and self.change_type in ("new", "changed"):
            local = fields.Datetime.context_timestamp(self, hold)
            body = _("Approved. Payments to %(account)s can start on %(when)s, after the hold.",
                     account=self.account_number, when=local.strftime("%b %d, %I:%M %p"))
        else:
            body = _("Approved. %(account)s can be paid.", account=self.account_number)
        self.message_post(body=body)
        if self.move_id:
            self.move_id.sudo().message_post(body=_("Recipient bank change %s approved; the bill can be paid.",
                                                    self.name))

    def action_reject(self):
        for req in self:
            req._check_user("account.group_validate_bank_account",
                            _("Only users with the Validate Bank Account right can reject bank changes."))
            if req.state not in PENDING:
                raise UserError(_("%s is already closed.", req.name))
            if not (req.reject_reason or "").strip():
                raise UserError(_("Write the reason for the rejection first."))
            req.write({"state": "rejected", "rejected_by": self.env.user.id})
            req._restore()
            req.activity_unlink(["mail.mail_activity_data_todo"])
        return True

    def _restore(self):
        """Put back what was there before the change, when it was verified then."""
        self.ensure_one()
        old = self.old_values or {}
        ctx = {"bank_change_approved": True, "bank_change_skip": True}
        if self.change_type == "changed" and self.bank_id and old:
            vals = self._restore_vals(old)
            if old.get("trusted") == _("Yes"):
                vals["allow_out_payment"] = True
            self.bank_id.sudo().with_context(**ctx).write(vals)
            self.message_post(body=_("Rejected: the account was put back to %s.", old.get("account_number")))
        elif self.change_type == "bill_recipient" and self.move_id:
            self.move_id.sudo().with_context(**ctx).write({"partner_bank_id": self.previous_bank_id.id})
            self.move_id.sudo().message_post(body=_("Recipient bank change %s rejected; the previous recipient "
                                                    "was put back.", self.name))
            self.message_post(body=_("Rejected: the bill's recipient was put back."))
        elif self.change_type == "new" and self.bank_id:
            self.message_post(body=_("Rejected: the account stays untrusted and can't be paid."))

    def action_cancel(self):
        for req in self:
            if req.state not in PENDING:
                raise UserError(_("%s is already closed.", req.name))
            if self.env.user != req.requested_by and not self.env.user.has_group(
                    "account.group_validate_bank_account"):
                raise AccessError(_("Only the requester or an approver can cancel a request."))
            req.state = "cancelled"
            req.activity_unlink(["mail.mail_activity_data_todo"])
        return True

    def action_open_form(self):
        self.ensure_one()
        return {"type": "ir.actions.act_window", "res_model": "bank.change.request", "res_id": self.id,
                "view_mode": "form", "target": "current"}

    def action_open_bank(self):
        self.ensure_one()
        return {"type": "ir.actions.act_window", "res_model": "res.partner.bank", "res_id": self.bank_id.id,
                "view_mode": "form", "target": "current"}

    # ------------------------------------------------------------------ install
    @api.model
    def _create_baseline(self):
        banks = self.env["res.partner.bank"].sudo().search([("allow_out_payment", "=", True)])
        banks = banks.filtered(lambda b: not b._bank_change_is_own())
        done = set(self.sudo().search([("bank_id", "in", banks.ids)]).bank_id.ids)
        vals = [{
            "partner_id": b.partner_id.commercial_partner_id.id or b.partner_id.id,
            "bank_id": b.id, "account_number": b.account_number, "change_type": "baseline",
            "new_values": self._snapshot(b), "state": "approved", "requested_by": self.env.user.id,
            "company_id": (b.company_id or self.env.company).id,
            "note": _("Trusted before Bank Change Control was installed. Kept trusted so payments carry on; "
                      "verify it again at the next change."),
        } for b in banks if b.id not in done]
        if vals:
            self.sudo().create(vals)
        return len(vals)


    @api.model
    def _ensure_audit_rules(self):
        """With the free Octaverse Audit Log installed, bank accounts and bank changes get an audit rule each."""
        if "audit.rule" not in self.env:
            return False
        Rule = self.env["audit.rule"].sudo().with_context(active_test=False)
        for model in ("res.partner.bank", "bank.change.request", "bank.change.verification"):
            ir_model = self.env["ir.model"]._get(model)
            if not Rule.search_count([("model_id", "=", ir_model.id)]):
                Rule.create({"model_id": ir_model.id, "log_read": model == "res.partner.bank",
                             "retention_days": 3650})
        return True


class BankChangeVerification(models.Model):
    _name = "bank.change.verification"
    _description = "Bank Change Verification"
    _order = "date desc, id desc"

    request_id = fields.Many2one("bank.change.request", required=True, ondelete="cascade", index=True)
    method = fields.Selection([
        ("callback", "Call-back"), ("video", "Video call"), ("in_person", "In person"),
        ("letter", "Signed letter on file"),
    ], required=True, default="callback")
    phone_number = fields.Char("Number Called")
    phone_source = fields.Selection([
        ("record", "Contact on file"), ("invoice", "An earlier invoice"), ("contract", "Contract"),
        ("website", "Partner's official website"), ("request", "The request itself"),
    ], string="Where the Number Came From")
    contact_name = fields.Char("Person Spoken To")
    outcome = fields.Selection([("confirmed", "Confirmed"), ("not_confirmed", "Not confirmed"),
                                ("no_answer", "No answer")], required=True, default="confirmed")
    note = fields.Text()
    verified_by = fields.Many2one("res.users", required=True, default=lambda s: s.env.user)
    date = fields.Datetime(required=True, default=fields.Datetime.now)

    def _label(self, field):
        return dict(self._fields[field]._description_selection(self.env)).get(self[field], "")

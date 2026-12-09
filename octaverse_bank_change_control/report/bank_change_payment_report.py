from odoo import fields, models, tools
from odoo.tools import SQL


class BankChangePaymentReport(models.Model):
    """Payments made to an account soon after its details were approved: the ones worth a second look."""
    _name = "bank.change.payment.report"
    _description = "Payments After a Bank Change"
    _auto = False
    _order = "payment_date desc"

    payment_id = fields.Many2one("account.payment", readonly=True)
    partner_id = fields.Many2one("res.partner", readonly=True)
    bank_id = fields.Many2one("res.partner.bank", "Bank Account", readonly=True)
    request_id = fields.Many2one("bank.change.request", "Bank Change", readonly=True)
    approved_on = fields.Datetime(readonly=True)
    payment_date = fields.Date(readonly=True)
    days_after = fields.Integer("Days After Approval", readonly=True, aggregator="min")
    amount = fields.Monetary(readonly=True, currency_field="currency_id")
    currency_id = fields.Many2one("res.currency", readonly=True)
    company_id = fields.Many2one("res.company", readonly=True)

    def init(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        self.env.cr.execute(SQL("""
            CREATE OR REPLACE VIEW %s AS (
                SELECT p.id AS id, p.id AS payment_id, p.partner_id, p.partner_bank_id AS bank_id,
                       r.id AS request_id, r.approved_on, p.date AS payment_date,
                       (p.date - (r.approved_on AT TIME ZONE 'UTC')::date) AS days_after,
                       ABS(p.amount_company_currency_signed) AS amount, c.currency_id, p.company_id
                  FROM account_payment p
                  JOIN res_company c ON c.id = p.company_id
                  JOIN LATERAL (
                        SELECT rq.id, COALESCE(rq.approved2_on, rq.approved_on) AS approved_on
                          FROM bank_change_request rq
                         WHERE rq.bank_id = p.partner_bank_id AND rq.state = 'approved'
                           AND rq.change_type IN ('new', 'changed')
                           AND COALESCE(rq.approved2_on, rq.approved_on)::date <= p.date
                      ORDER BY COALESCE(rq.approved2_on, rq.approved_on) DESC LIMIT 1
                  ) r ON TRUE
                 WHERE p.payment_type = 'outbound' AND p.state NOT IN ('draft', 'canceled', 'rejected')
            )""", SQL.identifier(self._table)))

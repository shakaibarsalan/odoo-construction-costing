from odoo import fields, models, tools

from .boq_line import BOQ_CATEGORIES


class BudgetReport(models.Model):
    """Budget vs actual, one row per BOQ line and kind, as a database view.

    The view is in long format (a budget row and an actual row per BOQ line)
    so the graph view can put budget and actual side by side, grouped by
    `kind`. For the pivot, each row also carries budget_amount, actual_amount
    and variance, so those sum correctly as separate measures; grouping the
    pivot by kind would give a Total column that adds budget to actual.
    """

    _name = "construction.budget.report"
    _description = "Budget vs Actual"
    _auto = False
    _order = "project_id, boq_line_id, kind"

    project_id = fields.Many2one("construction.project", readonly=True)
    boq_line_id = fields.Many2one("construction.boq.line", string="BOQ item", readonly=True)
    category = fields.Selection(BOQ_CATEGORIES, readonly=True)
    kind = fields.Selection([("budget", "Budget"), ("actual", "Actual")], readonly=True)
    amount = fields.Float(readonly=True)
    budget_amount = fields.Float(string="Budget", readonly=True)
    actual_amount = fields.Float(string="Actual", readonly=True)
    variance = fields.Float(readonly=True, help="Budget minus actual.")
    company_id = fields.Many2one("res.company", readonly=True)

    def init(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        self.env.cr.execute(
            f"""
            CREATE OR REPLACE VIEW {self._table} AS (
                SELECT b.id * 2 AS id, b.project_id, b.id AS boq_line_id, b.category,
                       'budget' AS kind, b.amount AS amount,
                       b.amount AS budget_amount, 0 AS actual_amount, b.amount AS variance, p.company_id
                  FROM construction_boq_line b
                  JOIN construction_project p ON p.id = b.project_id
                UNION ALL
                SELECT b.id * 2 + 1 AS id, b.project_id, b.id AS boq_line_id, b.category,
                       'actual' AS kind, COALESCE(a.total, 0) AS amount,
                       0 AS budget_amount, COALESCE(a.total, 0) AS actual_amount,
                       -COALESCE(a.total, 0) AS variance, p.company_id
                  FROM construction_boq_line b
                  JOIN construction_project p ON p.id = b.project_id
                  LEFT JOIN (
                        SELECT l.boq_line_id, SUM(l.subtotal) AS total
                          FROM construction_requisition_line l
                          JOIN construction_material_requisition r ON r.id = l.requisition_id
                         WHERE r.state = 'approved'
                         GROUP BY l.boq_line_id
                  ) a ON a.boq_line_id = b.id
            )
            """
        )

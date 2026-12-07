from odoo import api, fields, models

BOQ_CATEGORIES = [
    ("civil", "Civil works"),
    ("structural", "Structural"),
    ("finishing", "Finishing"),
    ("mep", "MEP"),
    ("external", "External works"),
]


class ConstructionBoqLine(models.Model):
    """One line of the bill of quantities: what will be built, how much, at what rate."""

    _name = "construction.boq.line"
    _description = "BOQ Line"
    _order = "project_id, sequence, id"
    _rec_names_search = ["code", "name"]

    project_id = fields.Many2one("construction.project", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(default=10)
    code = fields.Char(string="Item no.", help="BOQ item number, e.g. 3.2")
    name = fields.Char(string="Description", required=True)
    category = fields.Selection(BOQ_CATEGORIES, required=True, default="civil")
    uom_id = fields.Many2one("uom.uom", string="Unit", required=True)
    quantity = fields.Float(digits="Product Unit of Measure", required=True)
    rate = fields.Monetary(required=True)
    currency_id = fields.Many2one(related="project_id.currency_id")
    amount = fields.Monetary(compute="_compute_amount", store=True, string="Budget")
    requisition_line_ids = fields.One2many("construction.requisition.line", "boq_line_id")
    actual_amount = fields.Monetary(compute="_compute_actual", store=True, string="Actual")
    variance = fields.Monetary(compute="_compute_actual", store=True)
    consumed_pct = fields.Float(compute="_compute_actual", store=True, string="Used (%)")

    _sql_constraints = [
        ("quantity_positive", "CHECK(quantity >= 0)", "BOQ quantity can't be negative."),
        ("rate_positive", "CHECK(rate >= 0)", "BOQ rate can't be negative."),
    ]

    @api.depends("quantity", "rate")
    def _compute_amount(self):
        for line in self:
            line.amount = line.quantity * line.rate

    @api.depends("amount", "requisition_line_ids.subtotal", "requisition_line_ids.requisition_id.state")
    def _compute_actual(self):
        for line in self:
            approved = line.requisition_line_ids.filtered(lambda r: r.requisition_id.state == "approved")
            actual = sum(approved.mapped("subtotal"))
            line.actual_amount = actual
            line.variance = line.amount - actual
            line.consumed_pct = (actual / line.amount * 100.0) if line.amount else 0.0

    @api.depends("code", "name")
    def _compute_display_name(self):
        for line in self:
            line.display_name = f"{line.code} {line.name}" if line.code else line.name

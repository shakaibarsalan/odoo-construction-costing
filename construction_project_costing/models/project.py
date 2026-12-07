from odoo import _, api, fields, models


class ConstructionProject(models.Model):
    _name = "construction.project"
    _description = "Construction Project"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "date_start desc, id desc"

    name = fields.Char(required=True, tracking=True)
    code = fields.Char(help="Short reference used on site, e.g. CVR-B.")
    partner_id = fields.Many2one("res.partner", string="Client")
    site_address = fields.Char()
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related="company_id.currency_id")
    manager_id = fields.Many2one(
        "res.users",
        string="Project manager",
        required=True,
        tracking=True,
        default=lambda self: self.env.user,
        help="Gives the second (final) approval on material requisitions.",
    )
    site_engineer_ids = fields.Many2many(
        "res.users",
        "construction_project_engineer_rel",
        "project_id",
        "user_id",
        string="Site engineers",
        help="Give the first approval on material requisitions for this project.",
    )
    member_ids = fields.Many2many(
        "res.users",
        "construction_project_member_rel",
        "project_id",
        "user_id",
        string="Site team",
        help="Storekeepers and supervisors who can raise requisitions.",
    )
    date_start = fields.Date(string="Start")
    date_end = fields.Date(string="Planned finish")
    state = fields.Selection(
        [("planning", "Planning"), ("in_progress", "In progress"), ("on_hold", "On hold"), ("done", "Done")],
        default="planning",
        required=True,
        tracking=True,
    )
    boq_line_ids = fields.One2many("construction.boq.line", "project_id", string="Bill of quantities")
    requisition_ids = fields.One2many("construction.material.requisition", "project_id")
    unit_ids = fields.One2many("construction.property.unit", "project_id", string="Property units")

    budget_total = fields.Monetary(compute="_compute_totals", store=True, string="Budget (BOQ)")
    actual_total = fields.Monetary(compute="_compute_totals", store=True, string="Actual (approved)")
    variance = fields.Monetary(compute="_compute_totals", store=True, help="Budget minus actual.")
    consumed_pct = fields.Float(compute="_compute_totals", store=True, string="Budget used (%)")
    requisition_count = fields.Integer(compute="_compute_counts")
    unit_count = fields.Integer(compute="_compute_counts")

    _sql_constraints = [
        ("code_company_uniq", "unique(code, company_id)", "Project codes must be unique."),
    ]

    @api.depends("boq_line_ids.amount", "boq_line_ids.actual_amount")
    def _compute_totals(self):
        for project in self:
            budget = sum(project.boq_line_ids.mapped("amount"))
            actual = sum(project.boq_line_ids.mapped("actual_amount"))
            project.budget_total = budget
            project.actual_total = actual
            project.variance = budget - actual
            project.consumed_pct = (actual / budget * 100.0) if budget else 0.0

    def _compute_counts(self):
        for project in self:
            project.requisition_count = len(project.requisition_ids)
            project.unit_count = len(project.unit_ids)

    def action_view_requisitions(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Requisitions"),
            "res_model": "construction.material.requisition",
            "view_mode": "tree,form",
            "domain": [("project_id", "=", self.id)],
            "context": {"default_project_id": self.id},
        }

    def action_view_budget(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id("construction_project_costing.action_budget_report")
        action["domain"] = [("project_id", "=", self.id)]
        action["context"] = {"pivot_row_groupby": ["category", "boq_line_id"], "graph_groupbys": ["category", "kind"]}
        return action

    def action_view_units(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Property units"),
            "res_model": "construction.property.unit",
            "view_mode": "tree,form",
            "domain": [("project_id", "=", self.id)],
            "context": {"default_project_id": self.id},
        }

    def _is_engineer(self, user):
        return user in self.site_engineer_ids

    def _is_manager(self, user):
        return user == self.manager_id

"""Material requisitions with two approvals: a site engineer, then the project manager.

Who can approve is checked here in Python, not only by hiding buttons in the
view, because buttons can be called through RPC. Two rules on top of the
security groups:
- the approver has to be assigned to that project (engineer or manager);
- nobody approves their own requisition, and the two approvals come from two
  different people.
Lines are frozen once a requisition leaves draft, so the amount that was
approved is the amount that counts as actual cost.
"""

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

STATES = [
    ("draft", "Draft"),
    ("submitted", "Waiting for site engineer"),
    ("engineer_approved", "Waiting for project manager"),
    ("approved", "Approved"),
    ("rejected", "Rejected"),
]
GROUP = "construction_project_costing.group_construction_"
# Only the approval methods may change these, and they write them with sudo()
# after their own checks. Without this, anyone with write access could set
# state='approved' through RPC.
PROTECTED = {"state", "engineer_approver_id", "engineer_approved_on", "manager_approver_id", "manager_approved_on"}


class MaterialRequisition(models.Model):
    _name = "construction.material.requisition"
    _description = "Material Requisition"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "date_request desc, id desc"

    name = fields.Char(string="Reference", default="New", readonly=True, copy=False)
    project_id = fields.Many2one("construction.project", required=True, tracking=True, index=True)
    requested_by = fields.Many2one("res.users", required=True, default=lambda self: self.env.user, tracking=True)
    date_request = fields.Date(string="Requested on", required=True, default=fields.Date.context_today)
    date_required = fields.Date(string="Needed on site by")
    state = fields.Selection(STATES, default="draft", required=True, tracking=True, copy=False)
    line_ids = fields.One2many("construction.requisition.line", "requisition_id", copy=True)
    currency_id = fields.Many2one(related="project_id.currency_id")
    amount_total = fields.Monetary(compute="_compute_amount_total", store=True, string="Total")
    over_budget = fields.Boolean(compute="_compute_over_budget", help="Approving this would take a BOQ line over its budget.")
    engineer_approver_id = fields.Many2one("res.users", string="Approved by engineer", readonly=True, copy=False, tracking=True)
    engineer_approved_on = fields.Datetime(readonly=True, copy=False)
    manager_approver_id = fields.Many2one("res.users", string="Approved by manager", readonly=True, copy=False, tracking=True)
    manager_approved_on = fields.Datetime(readonly=True, copy=False)
    reject_reason = fields.Text(copy=False)
    note = fields.Text()

    @api.depends("line_ids.subtotal")
    def _compute_amount_total(self):
        for req in self:
            req.amount_total = sum(req.line_ids.mapped("subtotal"))

    @api.depends("line_ids.subtotal", "line_ids.boq_line_id.actual_amount", "state")
    def _compute_over_budget(self):
        for req in self:
            req.over_budget = bool(req._over_budget_lines()) if req.state != "approved" else False

    def _over_budget_lines(self):
        """BOQ lines this requisition would push over budget, with the overrun."""
        self.ensure_one()
        totals = {}
        for line in self.line_ids:
            totals[line.boq_line_id] = totals.get(line.boq_line_id, 0.0) + line.subtotal
        return {
            boq: boq.actual_amount + extra - boq.amount
            for boq, extra in totals.items()
            if boq.actual_amount + extra > boq.amount
        }

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("state", "draft") != "draft" and not self.env.su:
                raise AccessError(_("New requisitions start as drafts."))
            if vals.get("name", "New") == "New":
                vals["name"] = self.env["ir.sequence"].next_by_code("construction.material.requisition") or "New"
        return super().create(vals_list)

    def write(self, vals):
        if PROTECTED & set(vals) and not self.env.su:
            raise AccessError(_("Use the approval buttons to change a requisition's status."))
        return super().write(vals)

    # Approval steps.

    def _check_state(self, *allowed):
        for req in self:
            if req.state not in allowed:
                raise UserError(_("%(ref)s is %(state)s; this step isn't possible now.",
                                  ref=req.name, state=dict(STATES)[req.state]))

    def _is_admin(self):
        return self.env.user.has_group(GROUP + "admin")

    def action_submit(self):
        self._check_state("draft")
        for req in self:
            if not req.line_ids:
                raise UserError(_("Add at least one line before submitting %s.", req.name))
            req.sudo().state = "submitted"
            for engineer in req.project_id.site_engineer_ids:
                req.activity_schedule(
                    "mail.mail_activity_data_todo",
                    user_id=engineer.id,
                    summary=_("Check requisition %s", req.name),
                )
        return True

    def action_engineer_approve(self):
        self._check_state("submitted")
        user = self.env.user
        for req in self:
            allowed = self._is_admin() or (
                user.has_group(GROUP + "engineer") and req.project_id._is_engineer(user)
            )
            if not allowed:
                raise AccessError(_("Only a site engineer assigned to %s can give the first approval.",
                                    req.project_id.name))
            if user == req.requested_by:
                raise UserError(_("You can't approve a requisition you raised."))
            req.sudo().write({"state": "engineer_approved", "engineer_approver_id": user.id,
                              "engineer_approved_on": fields.Datetime.now()})
            req.activity_unlink(["mail.mail_activity_data_todo"])
            req.activity_schedule(
                "mail.mail_activity_data_todo",
                user_id=req.project_id.manager_id.id,
                summary=_("Approve requisition %s", req.name),
            )
        return True

    def action_manager_approve(self):
        self._check_state("engineer_approved")
        user = self.env.user
        for req in self:
            allowed = self._is_admin() or (
                user.has_group(GROUP + "manager") and req.project_id._is_manager(user)
            )
            if not allowed:
                raise AccessError(_("Only the project manager of %s can give the final approval.",
                                    req.project_id.name))
            if user == req.requested_by:
                raise UserError(_("You can't approve a requisition you raised."))
            if user == req.engineer_approver_id:
                raise UserError(_("The two approvals have to come from two different people."))
            overruns = req._over_budget_lines()
            req.sudo().write({"state": "approved", "manager_approver_id": user.id,
                              "manager_approved_on": fields.Datetime.now()})
            req.activity_unlink(["mail.mail_activity_data_todo"])
            if overruns:
                lines = ", ".join(f"{boq.display_name} by {amount:,.0f}" for boq, amount in overruns.items())
                req.message_post(body=_("Approved over budget: %s", lines))
        return True

    def action_reject(self):
        self._check_state("submitted", "engineer_approved")
        user = self.env.user
        for req in self:
            project = req.project_id
            if not (self._is_admin() or project._is_engineer(user) or project._is_manager(user)):
                raise AccessError(_("Only the engineers or manager of %s can reject it.", project.name))
            if not req.reject_reason:
                raise UserError(_("Write the reason in 'Reject reason' first."))
            req.sudo().state = "rejected"
            req.activity_unlink(["mail.mail_activity_data_todo"])
            req.message_post(body=_("Rejected: %s", req.reject_reason))
        return True

    def action_reset_draft(self):
        self._check_state("rejected")
        self.sudo().write({"state": "draft", "engineer_approver_id": False, "engineer_approved_on": False,
                    "manager_approver_id": False, "manager_approved_on": False})
        return True

    def unlink(self):
        if any(req.state not in ("draft", "rejected") for req in self):
            raise UserError(_("Only draft or rejected requisitions can be deleted."))
        return super().unlink()


class RequisitionLine(models.Model):
    _name = "construction.requisition.line"
    _description = "Material Requisition Line"

    requisition_id = fields.Many2one("construction.material.requisition", required=True, ondelete="cascade", index=True)
    project_id = fields.Many2one(related="requisition_id.project_id", store=True)
    boq_line_id = fields.Many2one("construction.boq.line", string="BOQ item", required=True, ondelete="restrict")
    description = fields.Char()
    uom_id = fields.Many2one(related="boq_line_id.uom_id", string="Unit")
    quantity = fields.Float(digits="Product Unit of Measure", required=True, default=1.0)
    unit_cost = fields.Monetary(required=True)
    currency_id = fields.Many2one(related="requisition_id.currency_id")
    subtotal = fields.Monetary(compute="_compute_subtotal", store=True)
    state = fields.Selection(related="requisition_id.state", store=True)

    _sql_constraints = [
        ("quantity_positive", "CHECK(quantity > 0)", "Quantity must be more than zero."),
    ]

    @api.depends("quantity", "unit_cost")
    def _compute_subtotal(self):
        for line in self:
            line.subtotal = line.quantity * line.unit_cost

    @api.onchange("boq_line_id")
    def _onchange_boq_line(self):
        if self.boq_line_id:
            self.unit_cost = self.boq_line_id.rate
            self.description = self.description or self.boq_line_id.name

    @api.constrains("boq_line_id", "requisition_id")
    def _check_same_project(self):
        for line in self:
            if line.boq_line_id.project_id != line.requisition_id.project_id:
                raise ValidationError(_("%(item)s belongs to another project.", item=line.boq_line_id.display_name))

    def _check_editable(self):
        if any(line.requisition_id.state != "draft" for line in self):
            raise UserError(_("Lines can only change while the requisition is a draft."))

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines._check_editable()
        return lines

    def write(self, vals):
        self._check_editable()
        return super().write(vals)

    def unlink(self):
        self._check_editable()
        return super().unlink()

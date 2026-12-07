from odoo import api, fields, models


class PropertyUnit(models.Model):
    _name = "construction.property.unit"
    _description = "Property Unit"
    _order = "project_id, name"

    name = fields.Char(string="Unit", required=True, help="e.g. B-204")
    project_id = fields.Many2one("construction.project", required=True, ondelete="restrict", index=True)
    unit_type = fields.Selection(
        [("apartment", "Apartment"), ("shop", "Shop"), ("office", "Office"), ("plot", "Plot")],
        required=True,
        default="apartment",
    )
    floor = fields.Char()
    area_sqft = fields.Float(string="Area (sq ft)")
    price = fields.Monetary(required=True)
    currency_id = fields.Many2one(related="project_id.currency_id")
    state = fields.Selection(
        [("available", "Available"), ("booked", "Booked"), ("sold", "Sold")],
        default="available",
        required=True,
        readonly=True,
    )
    booking_ids = fields.One2many("construction.property.booking", "unit_id")
    price_per_sqft = fields.Monetary(compute="_compute_price_per_sqft")

    _sql_constraints = [
        ("name_project_uniq", "unique(name, project_id)", "Unit numbers must be unique within a project."),
    ]

    @api.depends("price", "area_sqft")
    def _compute_price_per_sqft(self):
        for unit in self:
            unit.price_per_sqft = unit.price / unit.area_sqft if unit.area_sqft else 0.0

    @api.depends("name", "project_id.code")
    def _compute_display_name(self):
        for unit in self:
            unit.display_name = f"{unit.project_id.code} {unit.name}" if unit.project_id.code else unit.name

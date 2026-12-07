"""Unit bookings and instalment schedules, with a daily job that flags overdue instalments.

The schedule is a down payment on the booking date plus N equal instalments,
monthly or quarterly. Amounts are rounded to the currency and the last
instalment takes the rounding difference, so the schedule always adds up to
the agreed price exactly.
"""

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError


class PropertyBooking(models.Model):
    _name = "construction.property.booking"
    _description = "Property Booking"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "booking_date desc, id desc"

    name = fields.Char(string="Reference", default="New", readonly=True, copy=False)
    unit_id = fields.Many2one("construction.property.unit", required=True, tracking=True, index=True)
    project_id = fields.Many2one(related="unit_id.project_id", store=True)
    customer_id = fields.Many2one("res.partner", required=True, tracking=True)
    user_id = fields.Many2one("res.users", string="Salesperson", default=lambda self: self.env.user, tracking=True)
    booking_date = fields.Date(required=True, default=fields.Date.context_today)
    price = fields.Monetary(required=True, tracking=True)
    currency_id = fields.Many2one(related="unit_id.currency_id")
    down_payment_pct = fields.Float(string="Down payment (%)", default=20.0)
    instalment_count = fields.Integer(string="Instalments", default=12)
    frequency = fields.Selection([("monthly", "Monthly"), ("quarterly", "Quarterly")], default="monthly", required=True)
    first_due_date = fields.Date(string="First instalment due")
    state = fields.Selection(
        [("draft", "Draft"), ("confirmed", "Confirmed"), ("completed", "Fully paid"), ("cancelled", "Cancelled")],
        default="draft",
        required=True,
        tracking=True,
        copy=False,
    )
    instalment_ids = fields.One2many("construction.property.instalment", "booking_id", copy=False)
    amount_paid = fields.Monetary(compute="_compute_amounts", store=True)
    amount_due = fields.Monetary(compute="_compute_amounts", store=True, string="Balance")
    overdue_amount = fields.Monetary(compute="_compute_amounts", store=True)
    overdue_count = fields.Integer(compute="_compute_amounts", store=True)

    _sql_constraints = [
        ("price_positive", "CHECK(price > 0)", "The price must be more than zero."),
        ("instalments_positive", "CHECK(instalment_count >= 1)", "At least one instalment is needed."),
        ("down_payment_range", "CHECK(down_payment_pct >= 0 AND down_payment_pct < 100)",
         "The down payment must be between 0 and 100%."),
    ]

    @api.depends("price", "instalment_ids.amount", "instalment_ids.amount_paid", "instalment_ids.state")
    def _compute_amounts(self):
        for booking in self:
            live = booking.instalment_ids.filtered(lambda i: i.state != "cancelled")
            booking.amount_paid = sum(live.mapped("amount_paid"))
            booking.amount_due = booking.price - booking.amount_paid if booking.state != "cancelled" else 0.0
            overdue = live.filtered(lambda i: i.state == "overdue")
            booking.overdue_amount = sum(i.amount - i.amount_paid for i in overdue)
            booking.overdue_count = len(overdue)

    @api.onchange("unit_id")
    def _onchange_unit(self):
        if self.unit_id:
            self.price = self.unit_id.price

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", "New") == "New":
                vals["name"] = self.env["ir.sequence"].next_by_code("construction.property.booking") or "New"
        return super().create(vals_list)

    @api.constrains("unit_id", "state")
    def _check_one_live_booking(self):
        for booking in self.filtered(lambda b: b.state in ("confirmed", "completed")):
            others = self.search_count([
                ("unit_id", "=", booking.unit_id.id),
                ("state", "in", ("confirmed", "completed")),
                ("id", "!=", booking.id),
            ])
            if others:
                raise ValidationError(_("%s already has a confirmed booking.", booking.unit_id.display_name))

    def _schedule_values(self):
        """Down payment plus equal instalments; the last one absorbs the rounding."""
        self.ensure_one()
        currency = self.currency_id
        months = 3 if self.frequency == "quarterly" else 1
        down = currency.round(self.price * self.down_payment_pct / 100.0)
        rest = self.price - down
        each = currency.round(rest / self.instalment_count)
        # Count every due date from one anchor. Stepping from the previous due
        # date drifts after a short month: 31 Jan, 28 Feb, then 28 Mar.
        if self.first_due_date:
            anchor, offset = self.first_due_date, 0
        else:
            anchor, offset = self.booking_date, 1
        values = []
        if down:
            values.append({"sequence": 0, "name": _("Down payment"), "due_date": self.booking_date, "amount": down})
        for i in range(self.instalment_count):
            amount = each if i < self.instalment_count - 1 else currency.round(rest - each * (self.instalment_count - 1))
            values.append({
                "sequence": i + 1,
                "name": _("Instalment %(n)s of %(total)s", n=i + 1, total=self.instalment_count),
                "due_date": anchor + relativedelta(months=months * (i + offset)),
                "amount": amount,
            })
        return values

    def action_confirm(self):
        for booking in self:
            if booking.state != "draft":
                raise UserError(_("Only draft bookings can be confirmed."))
            if booking.unit_id.state != "available":
                raise UserError(_("%s is not available.", booking.unit_id.display_name))
            booking.instalment_ids = [(5, 0, 0)] + [(0, 0, vals) for vals in booking._schedule_values()]
            booking.state = "confirmed"
            booking.unit_id.state = "booked"
        return True

    def action_cancel(self):
        for booking in self:
            if booking.state not in ("draft", "confirmed"):
                raise UserError(_("Only draft or confirmed bookings can be cancelled."))
            booking.instalment_ids.filtered(lambda i: i.state in ("pending", "overdue")).write({"state": "cancelled"})
            if booking.state == "confirmed":
                booking.unit_id.state = "available"
            booking.state = "cancelled"
        return True

    def _demo_mark_paid(self, count):
        """Demo data only: mark the first `count` instalments paid on their due dates."""
        for booking in self:
            for inst in booking.instalment_ids.sorted("sequence")[:count]:
                inst.write({"amount_paid": inst.amount, "payment_date": inst.due_date, "state": "paid"})
        return True

    def _check_completed(self):
        for booking in self.filtered(lambda b: b.state == "confirmed"):
            live = booking.instalment_ids.filtered(lambda i: i.state != "cancelled")
            if live and all(i.state == "paid" for i in live):
                booking.state = "completed"
                booking.unit_id.state = "sold"
                booking.message_post(body=_("All instalments received. %s is sold.", booking.unit_id.display_name))


class PropertyInstalment(models.Model):
    _name = "construction.property.instalment"
    _description = "Instalment"
    _order = "booking_id, sequence, due_date"

    booking_id = fields.Many2one("construction.property.booking", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer()
    name = fields.Char(required=True)
    customer_id = fields.Many2one(related="booking_id.customer_id", store=True)
    unit_id = fields.Many2one(related="booking_id.unit_id", store=True)
    project_id = fields.Many2one(related="booking_id.project_id", store=True)
    due_date = fields.Date(required=True, index=True)
    amount = fields.Monetary(required=True)
    amount_paid = fields.Monetary()
    payment_date = fields.Date()
    currency_id = fields.Many2one(related="booking_id.currency_id")
    state = fields.Selection(
        [("pending", "Pending"), ("overdue", "Overdue"), ("paid", "Paid"), ("cancelled", "Cancelled")],
        default="pending",
        required=True,
        index=True,
    )
    days_overdue = fields.Integer(compute="_compute_days_overdue")

    def _compute_days_overdue(self):
        today = fields.Date.context_today(self)
        for inst in self:
            late = inst.state == "overdue" and inst.due_date and inst.due_date < today
            inst.days_overdue = (today - inst.due_date).days if late else 0

    def action_register_payment(self):
        """Record the full instalment as received today."""
        for inst in self:
            if inst.state not in ("pending", "overdue"):
                raise UserError(_("%s is already %s.", inst.name, inst.state))
            inst.write({"amount_paid": inst.amount, "payment_date": fields.Date.context_today(self), "state": "paid"})
        self.booking_id._check_completed()
        return True

    def write(self, vals):
        res = super().write(vals)
        if "amount_paid" in vals and "state" not in vals:
            # A partial payment typed into the schedule: settle it if it now covers the amount.
            done = self.filtered(lambda i: i.state in ("pending", "overdue") and i.amount_paid >= i.amount)
            if done:
                done.write({"state": "paid", "payment_date": fields.Date.context_today(self)})
                done.booking_id._check_completed()
        return res

    @api.model
    def _cron_flag_overdue(self):
        """Daily: mark unpaid instalments past their due date as overdue and tell the salesperson."""
        today = fields.Date.context_today(self)
        late = self.search([("state", "=", "pending"), ("due_date", "<", today)])
        late.write({"state": "overdue"})
        for booking in late.booking_id:
            mine = late.filtered(lambda i: i.booking_id == booking)
            lines = ", ".join(f"{i.name} ({i.due_date})" for i in mine)
            booking.message_post(body=_("Now overdue: %s", lines))
            if booking.user_id:
                balance = f"{booking.overdue_amount:,.0f}"
                booking.activity_schedule(
                    "mail.mail_activity_data_todo",
                    user_id=booking.user_id.id,
                    summary=_("Follow up on overdue instalments"),
                    note=_("Overdue balance: %s", balance),
                )
        return len(late)

from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged
from odoo.tests.common import new_test_user

from .common import MODULE, ConstructionCase


@tagged("post_install", "-at_install")
class TestProperty(ConstructionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.sales = new_test_user(cls.env, login="t_sales", groups=f"base.group_user,{MODULE}.group_property_sales")
        cls.buyer = cls.env["res.partner"].create({"name": "Test Buyer"})
        Unit = cls.env["construction.property.unit"]
        cls.unit = Unit.create({"name": "A-1", "project_id": cls.project.id, "area_sqft": 1000, "price": 10_000_000})
        cls.unit2 = Unit.create({"name": "A-2", "project_id": cls.project.id, "area_sqft": 1000, "price": 10_000_000})

    def booking(self, **kw):
        vals = {"unit_id": self.unit.id, "customer_id": self.buyer.id, "price": 10_000_000,
                "down_payment_pct": 20, "instalment_count": 12, "frequency": "monthly",
                "booking_date": fields.Date.today()}
        vals.update(kw)
        return self.env["construction.property.booking"].with_user(self.sales).create(vals)

    def test_schedule_adds_up_exactly(self):
        b = self.booking(price=10_000_001, instalment_count=7)  # does not divide evenly
        b.action_confirm()
        amounts = b.instalment_ids.mapped("amount")
        self.assertEqual(len(amounts), 8)  # down payment + 7
        self.assertAlmostEqual(sum(amounts), 10_000_001, places=2)
        self.assertEqual(b.instalment_ids[0].name, "Down payment")
        self.assertEqual(b.instalment_ids[0].amount, b.currency_id.round(10_000_001 * 0.2))

    def test_monthly_and_quarterly_due_dates(self):
        start = fields.Date.from_string("2026-01-31")
        monthly = self.booking(booking_date=start)
        monthly.action_confirm()
        dues = monthly.instalment_ids.filtered(lambda i: i.sequence > 0).mapped("due_date")
        self.assertEqual(dues[0], fields.Date.from_string("2026-02-28"))  # end-of-month handled
        self.assertEqual(dues[1], fields.Date.from_string("2026-03-31"))  # no drift to 28 Mar
        self.assertEqual(dues[2], fields.Date.from_string("2026-04-30"))

        quarterly = self.booking(unit_id=self.unit2.id, booking_date=start, frequency="quarterly", instalment_count=4)
        quarterly.action_confirm()
        dues = quarterly.instalment_ids.filtered(lambda i: i.sequence > 0).mapped("due_date")
        self.assertEqual(dues, [start + relativedelta(months=3 * k) for k in range(1, 5)])

    def test_confirm_books_the_unit_and_blocks_a_second_booking(self):
        self.booking().action_confirm()
        self.assertEqual(self.unit.state, "booked")
        second = self.booking()
        with self.assertRaises(UserError):
            second.action_confirm()

    def test_one_live_booking_per_unit_even_without_the_button(self):
        self.booking().action_confirm()
        with self.assertRaises(ValidationError):
            self.booking().write({"state": "confirmed"})

    def test_cron_flags_overdue_and_tells_the_salesperson(self):
        b = self.booking(booking_date=fields.Date.today() - relativedelta(months=3, days=2), user_id=self.sales.id)
        b.action_confirm()
        b.instalment_ids.filtered(lambda i: i.sequence <= 1).action_register_payment()

        flagged = self.env["construction.property.instalment"]._cron_flag_overdue()

        self.assertEqual(flagged, 2)  # instalments 2 and 3 are past due and unpaid
        self.assertEqual(b.overdue_count, 2)
        self.assertEqual(b.overdue_amount, sum(b.instalment_ids.filtered(lambda i: i.state == "overdue").mapped("amount")))
        self.assertEqual(b.activity_ids.user_id, self.sales)
        self.assertTrue(any("Now overdue" in (m.body or "") for m in b.message_ids))
        self.assertEqual(self.env["construction.property.instalment"]._cron_flag_overdue(), 0)  # idempotent

    def test_partial_payment_then_settled(self):
        b = self.booking(instalment_count=1, down_payment_pct=0)
        b.action_confirm()
        inst = b.instalment_ids
        inst.amount_paid = 4_000_000
        self.assertEqual(inst.state, "pending")
        self.assertEqual(b.amount_due, 6_000_000)
        inst.amount_paid = 10_000_000
        self.assertEqual(inst.state, "paid")

    def test_paying_everything_completes_the_sale(self):
        b = self.booking(instalment_count=2)
        b.action_confirm()
        b.instalment_ids.action_register_payment()
        self.assertEqual(b.state, "completed")
        self.assertEqual(self.unit.state, "sold")
        self.assertEqual(b.amount_due, 0)

    def test_cancel_releases_the_unit_and_cancels_unpaid(self):
        b = self.booking()
        b.action_confirm()
        b.instalment_ids[0].action_register_payment()
        b.action_cancel()
        self.assertEqual(self.unit.state, "available")
        self.assertEqual(b.instalment_ids[0].state, "paid")
        self.assertTrue(all(i.state == "cancelled" for i in b.instalment_ids[1:]))

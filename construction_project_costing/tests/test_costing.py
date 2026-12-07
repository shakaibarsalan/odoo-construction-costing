from odoo.tests import tagged

from .common import ConstructionCase


@tagged("post_install", "-at_install")
class TestCosting(ConstructionCase):
    def test_boq_amount_and_project_budget(self):
        self.assertEqual(self.concrete.amount, 3_000_000)
        self.assertEqual(self.steel.amount, 2_800_000)
        self.assertEqual(self.project.budget_total, 5_800_000)
        self.assertEqual(self.project.actual_total, 0)
        self.assertEqual(self.concrete.display_name, "2.1 RCC slabs")

    def test_only_approved_requisitions_count_as_actual(self):
        approved = self.approve(self.make_requisition([(self.concrete, 40, 31000)]))
        pending = self.make_requisition([(self.steel, 2, 280000)])
        pending.with_user(self.storekeeper).action_submit()

        self.assertEqual(approved.state, "approved")
        self.assertEqual(self.concrete.actual_amount, 1_240_000)
        self.assertEqual(self.steel.actual_amount, 0)
        self.assertEqual(self.project.actual_total, 1_240_000)
        self.assertEqual(self.project.variance, 5_800_000 - 1_240_000)
        self.assertAlmostEqual(self.project.consumed_pct, 1_240_000 / 5_800_000 * 100, places=4)

    def test_budget_report_view_has_budget_and_actual_rows(self):
        self.approve(self.make_requisition([(self.concrete, 40, 31000), (self.steel, 1, 290000)]))
        self.env.flush_all()
        Report = self.env["construction.budget.report"]
        rows = Report.search([("project_id", "=", self.project.id)])
        self.assertEqual(len(rows), 4)  # two BOQ lines, a budget row and an actual row each
        totals = Report.read_group([("project_id", "=", self.project.id)], ["amount:sum"], ["kind"])
        by_kind = {t["kind"]: t["amount"] for t in totals}
        self.assertEqual(by_kind["budget"], 5_800_000)
        self.assertEqual(by_kind["actual"], 1_240_000 + 290_000)
        # The pivot measures sum to the same numbers without grouping by kind.
        [row] = Report.read_group([("project_id", "=", self.project.id)],
                                  ["budget_amount:sum", "actual_amount:sum", "variance:sum"], [])
        self.assertEqual(row["budget_amount"], 5_800_000)
        self.assertEqual(row["actual_amount"], 1_530_000)
        self.assertEqual(row["variance"], 5_800_000 - 1_530_000)

    def test_overrun_is_flagged_and_logged_but_not_blocked(self):
        req = self.make_requisition([(self.steel, 11, 280000)])  # 3.08M against a 2.8M line
        self.assertTrue(req.over_budget)
        self.approve(req)
        self.assertEqual(req.state, "approved")
        self.assertLess(self.steel.variance, 0)
        self.assertTrue(any("over budget" in (m.body or "") for m in req.message_ids))

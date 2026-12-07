from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged

from .common import ConstructionCase


@tagged("post_install", "-at_install")
class TestRequisition(ConstructionCase):
    def test_two_step_approval_happy_path(self):
        req = self.make_requisition([(self.concrete, 10, 30000)])
        self.assertTrue(req.name.startswith("MR/"))
        self.assertEqual(req.amount_total, 300_000)

        req.with_user(self.storekeeper).action_submit()
        self.assertEqual(req.state, "submitted")
        self.assertIn(self.engineer, req.activity_ids.user_id)

        req.with_user(self.engineer).action_engineer_approve()
        self.assertEqual(req.state, "engineer_approved")
        self.assertEqual(req.engineer_approver_id, self.engineer)
        self.assertEqual(req.activity_ids.user_id, self.manager)

        req.with_user(self.manager).action_manager_approve()
        self.assertEqual(req.state, "approved")
        self.assertEqual(req.manager_approver_id, self.manager)
        self.assertFalse(req.activity_ids)

    def test_manager_cannot_skip_the_engineer(self):
        req = self.make_requisition([(self.concrete, 1, 30000)])
        req.with_user(self.storekeeper).action_submit()
        with self.assertRaises(UserError):
            req.with_user(self.manager).action_manager_approve()

    def test_engineer_of_another_project_cannot_see_or_approve(self):
        req = self.make_requisition([(self.concrete, 1, 30000)])
        req.with_user(self.storekeeper).action_submit()
        Req = self.env["construction.material.requisition"].with_user(self.other_engineer)
        self.assertEqual(Req.search_count([("id", "=", req.id)]), 0)  # record rule
        with self.assertRaises(AccessError):
            req.with_user(self.other_engineer).action_engineer_approve()

    def test_manager_of_another_project_cannot_give_final_approval(self):
        req = self.make_requisition([(self.concrete, 1, 30000)])
        req.with_user(self.storekeeper).action_submit()
        req.with_user(self.engineer).action_engineer_approve()
        with self.assertRaises(AccessError):
            req.with_user(self.other_manager).action_manager_approve()

    def test_plain_site_staff_cannot_approve(self):
        req = self.make_requisition([(self.concrete, 1, 30000)])
        req.with_user(self.storekeeper).action_submit()
        with self.assertRaises(AccessError):
            req.with_user(self.storekeeper).action_engineer_approve()

    def test_nobody_approves_their_own_requisition(self):
        req = self.make_requisition([(self.concrete, 1, 30000)], user=self.engineer)
        req.with_user(self.engineer).action_submit()
        with self.assertRaises(UserError):
            req.with_user(self.engineer).action_engineer_approve()

    def test_the_two_approvals_need_two_people(self):
        self.project.site_engineer_ids = [(4, self.manager.id)]  # the manager also works as an engineer here
        req = self.make_requisition([(self.concrete, 1, 30000)])
        req.with_user(self.storekeeper).action_submit()
        req.with_user(self.manager).action_engineer_approve()
        with self.assertRaises(UserError):
            req.with_user(self.manager).action_manager_approve()

    def test_status_cannot_be_written_directly(self):
        req = self.make_requisition([(self.concrete, 1, 30000)])
        with self.assertRaises(AccessError):
            req.with_user(self.storekeeper).write({"state": "approved"})
        with self.assertRaises(AccessError):
            self.env["construction.material.requisition"].with_user(self.storekeeper).create(
                {"project_id": self.project.id, "state": "approved"})

    def test_lines_are_frozen_after_submit(self):
        req = self.make_requisition([(self.concrete, 1, 30000)])
        req.with_user(self.storekeeper).action_submit()
        with self.assertRaises(UserError):
            req.line_ids.with_user(self.storekeeper).write({"quantity": 500})
        with self.assertRaises(UserError):
            req.with_user(self.storekeeper).write({"line_ids": [(0, 0, {"boq_line_id": self.steel.id, "quantity": 1, "unit_cost": 1})]})

    def test_boq_line_must_belong_to_the_same_project(self):
        with self.assertRaises(ValidationError):
            self.make_requisition([(self.other_boq, 1, 700)])

    def test_cannot_submit_empty(self):
        req = self.env["construction.material.requisition"].with_user(self.storekeeper).create({"project_id": self.project.id})
        with self.assertRaises(UserError):
            req.with_user(self.storekeeper).action_submit()

    def test_reject_needs_a_reason_then_back_to_draft(self):
        req = self.make_requisition([(self.concrete, 1, 30000)])
        req.with_user(self.storekeeper).action_submit()
        with self.assertRaises(UserError):
            req.with_user(self.engineer).action_reject()
        req.with_user(self.engineer).reject_reason = "Wrong grade of concrete"
        req.with_user(self.engineer).action_reject()
        self.assertEqual(req.state, "rejected")
        req.with_user(self.storekeeper).action_reset_draft()
        self.assertEqual(req.state, "draft")
        self.assertFalse(req.engineer_approver_id)

    def test_approved_requisitions_cannot_be_deleted(self):
        req = self.approve(self.make_requisition([(self.concrete, 1, 30000)]))
        with self.assertRaises(UserError):
            req.unlink()

    def test_site_staff_only_see_their_projects(self):
        Project = self.env["construction.project"].with_user(self.storekeeper)
        self.assertEqual(Project.search([]), self.project)
        Boq = self.env["construction.boq.line"].with_user(self.storekeeper)
        self.assertNotIn(self.other_boq, Boq.search([]))

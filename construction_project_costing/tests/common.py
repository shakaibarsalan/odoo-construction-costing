from odoo.tests.common import TransactionCase, new_test_user

MODULE = "construction_project_costing"


class ConstructionCase(TransactionCase):
    """Two projects, a site team for the first, and a BOQ on each."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()

        def user(login, group):
            return new_test_user(cls.env, login=login, groups=f"base.group_user,{MODULE}.group_construction_{group}")

        cls.storekeeper = user("t_storekeeper", "user")
        cls.engineer = user("t_engineer", "engineer")
        cls.other_engineer = user("t_engineer2", "engineer")
        cls.manager = user("t_manager", "manager")
        cls.other_manager = user("t_manager2", "manager")

        Project = cls.env["construction.project"]
        cls.project = Project.create({
            "name": "Test Tower",
            "code": "TT",
            "manager_id": cls.manager.id,
            "site_engineer_ids": [(6, 0, cls.engineer.ids)],
            "member_ids": [(6, 0, cls.storekeeper.ids)],
        })
        cls.other_project = Project.create({
            "name": "Other Site",
            "code": "OS",
            "manager_id": cls.other_manager.id,
            "site_engineer_ids": [(6, 0, cls.other_engineer.ids)],
        })
        m3 = cls.env.ref("uom.product_uom_cubic_meter")
        ton = cls.env.ref("uom.product_uom_ton")
        Boq = cls.env["construction.boq.line"]
        cls.concrete = Boq.create({"project_id": cls.project.id, "code": "2.1", "name": "RCC slabs",
                                   "category": "structural", "uom_id": m3.id, "quantity": 100, "rate": 30000})
        cls.steel = Boq.create({"project_id": cls.project.id, "code": "2.2", "name": "Rebar",
                                "category": "structural", "uom_id": ton.id, "quantity": 10, "rate": 280000})
        cls.other_boq = Boq.create({"project_id": cls.other_project.id, "code": "1.1", "name": "Excavation",
                                    "category": "civil", "uom_id": m3.id, "quantity": 500, "rate": 700})

    def make_requisition(self, lines, user=None, project=None):
        env_user = user or self.storekeeper
        return self.env["construction.material.requisition"].with_user(env_user).create({
            "project_id": (project or self.project).id,
            "line_ids": [(0, 0, {"boq_line_id": boq.id, "quantity": qty, "unit_cost": cost}) for boq, qty, cost in lines],
        })

    def approve(self, req):
        req.with_user(req.requested_by).action_submit()
        req.with_user(self.engineer).action_engineer_approve()
        req.with_user(self.manager).action_manager_approve()
        return req

from datetime import timedelta

from odoo import fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests.common import TransactionCase, tagged


@tagged("post_install", "-at_install", "yorkjaya_project_qc")
class TestProjectPO(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.today = fields.Date.context_today(cls.env["yorkjaya.project"])
        cls.project = cls.env["yorkjaya.project"].create(
            {
                "name": "Instalasi Chiller PT Maju Jaya",
                "po_number": "PO-2026-001",
                "client_name": "PT Maju Jaya",
                "work_type": "instalasi",
                "start_date": cls.today,
                "deadline_date": cls.today + timedelta(days=14),
            }
        )
        cls.task = cls.env["yorkjaya.task"].create(
            {
                "name": "Pemasangan Pipa Utama",
                "project_id": cls.project.id,
                "supervisor_id": cls.env.user.id,
                "deadline_date": cls.today + timedelta(days=7),
            }
        )

    def test_project_valid_and_invalid_transitions(self):
        self.assertTrue(self.project.code.startswith("PRJ/"))
        self.project.action_start_project()
        self.assertEqual(self.project.state, "in_progress")
        self.project.action_submit_qc()
        self.assertEqual(self.project.state, "qc_review")
        with self.assertRaises(UserError):
            self.project.action_start_project()

    def test_task_valid_and_invalid_transitions(self):
        self.assertTrue(self.task.code.startswith("TSK/"))
        with self.assertRaises(UserError):
            self.task.action_ready_qc()
        self.task.action_start_work()
        self.assertEqual(self.task.state, "working")
        self.task.action_ready_qc()
        self.assertEqual(self.task.state, "qc_ready")

    def test_invalid_deadline_and_progress(self):
        with self.assertRaises(ValidationError):
            self.env["yorkjaya.project"].create(
                {
                    "name": "Proyek Tanggal Salah",
                    "po_number": "PO-2026-ERR",
                    "client_name": "PT Test",
                    "start_date": self.today,
                    "deadline_date": self.today - timedelta(days=1),
                }
            )
        with self.assertRaises(ValidationError):
            self.task.progress_percent = 120.0
from datetime import timedelta

from odoo import fields
from odoo.exceptions import ValidationError
from odoo.tests.common import TransactionCase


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

    def test_project_sequence_and_transition(self):
        self.assertTrue(self.project.code.startswith("PRJ/"))
        self.project.action_start_project()
        self.assertEqual(self.project.state, "in_progress")

    def test_invalid_deadline_date(self):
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
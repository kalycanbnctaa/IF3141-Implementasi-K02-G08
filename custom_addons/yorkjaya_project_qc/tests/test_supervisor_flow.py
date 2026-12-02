import base64
from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError
from odoo.tests.common import TransactionCase, tagged


@tagged("post_install", "-at_install", "yorkjaya_project_qc")
class TestSupervisorFlow(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.manager = cls.env.ref("yorkjaya_project_qc.user_yorkjaya_project_manager")
        cls.supervisor = cls.env.ref("yorkjaya_project_qc.user_yorkjaya_project_supervisor")
        cls.finance = cls.env.ref("yorkjaya_project_qc.user_yorkjaya_finance")

    def _submitted_bapp(self):
        today = fields.Date.context_today(self.env.user)
        project = self.env["yorkjaya.project"].create(
            {
                "name": "Instalasi Chiller Alur Supervisor",
                "po_number": "PO-FLOW-001",
                "client_name": "PT Pelanggan Uji",
                "contract_value": 80000000.0,
                "start_date": today - timedelta(days=5),
                "deadline_date": today + timedelta(days=20),
                "manager_id": self.manager.id,
                "state": "in_progress",
            }
        )
        task = self.env["yorkjaya.task"].create(
            {
                "name": "Pemasangan Unit Uji",
                "project_id": project.id,
                "supervisor_id": self.supervisor.id,
                "deadline_date": today + timedelta(days=10),
                "progress_percent": 100.0,
                "state": "qc_ready",
            }
        )
        self.env["yorkjaya.qc.result"].create(
            {
                "task_id": task.id,
                "item_name": "Uji fungsi unit",
                "acceptance_criteria": "Unit beroperasi normal",
                "is_mandatory": True,
                "result_status": "pass",
                "is_verified": True,
            }
        )
        task.state = "approved"
        bapp = self.env["yorkjaya.bapp"].create(
            {
                "project_id": project.id,
                "task_id": task.id,
                "supervisor_id": self.supervisor.id,
            }
        )
        bapp.action_submit_to_customer()
        return project, task, bapp

    def test_supervisor_approves_bapp_and_draft_invoice_is_created(self):
        project, task, bapp = self._submitted_bapp()
        self.assertEqual(project.state, "bapp_submitted")
        bapp_supervisor = bapp.with_user(self.supervisor)
        bapp_supervisor.write(
            {
                "customer_representative": "Perwakilan Uji",
                "signed_bapp_file": base64.b64encode(b"%PDF-1.4 uji"),
                "signed_bapp_filename": "uji.pdf",
            }
        )
        bapp_supervisor.action_record_approved()
        self.assertEqual(bapp.acceptance_status, "approved")
        self.assertEqual(task.state, "bapp_approved")
        invoice = self.env["yorkjaya.invoice"].with_user(self.finance).search([("bapp_id", "=", bapp.id)])
        self.assertEqual(len(invoice), 1)
        self.assertEqual(invoice.amount_untaxed, 80000000.0)
        with self.assertRaises(AccessError):
            invoice.with_user(self.supervisor).read(["amount_total"])
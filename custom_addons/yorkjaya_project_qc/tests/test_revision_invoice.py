"""Unit Test Integrasi F-10/FR-12 (Revisi Penolakan BAPP) dan F-11/FR-07 (Invoice)."""

import base64
from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests.common import TransactionCase, tagged


@tagged("post_install", "-at_install", "yorkjaya_project_qc")
class TestRevisionInvoice(TransactionCase):
    """Menguji alur penolakan BAPP, tindak lanjut revisi, dan penagihan Invoice."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        company = cls.env.company
        group_supervisor = cls.env.ref("yorkjaya_project_qc.group_yorkjaya_supervisor")
        group_manager = cls.env.ref("yorkjaya_project_qc.group_yorkjaya_manager")
        group_finance = cls.env.ref("yorkjaya_project_qc.group_yorkjaya_finance")
        group_admin = cls.env.ref("yorkjaya_project_qc.group_yorkjaya_admin")

        cls.user_supervisor = cls.env["res.users"].create(
            {
                "name": "Budi Supervisor",
                "login": "budi_supervisor_rev_test",
                "email": "budi.rev@yorkjaya.test",
                "company_id": company.id,
                "company_ids": [(6, 0, [company.id])],
                "groups_id": [(6, 0, [group_supervisor.id])],
            }
        )
        cls.user_manager = cls.env["res.users"].create(
            {
                "name": "Sari Manager",
                "login": "sari_manager_rev_test",
                "email": "sari.rev@yorkjaya.test",
                "company_id": company.id,
                "company_ids": [(6, 0, [company.id])],
                "groups_id": [(6, 0, [group_manager.id])],
            }
        )
        cls.user_finance = cls.env["res.users"].create(
            {
                "name": "Dina Finance",
                "login": "dina_finance_rev_test",
                "email": "dina.rev@yorkjaya.test",
                "company_id": company.id,
                "company_ids": [(6, 0, [company.id])],
                "groups_id": [(6, 0, [group_finance.id])],
            }
        )
        cls.user_admin = cls.env["res.users"].with_context(no_reset_password=True).create(
            {
                "name": "Admin Uji",
                "login": "admin_rev_test",
                "email": "admin.rev@yorkjaya.test",
                "company_id": company.id,
                "company_ids": [(6, 0, [company.id])],
                "groups_id": [(6, 0, [group_admin.id])],
            }
        )

    def _setup_project_and_submitted_bapp(self, po_code="PO-05-2026-001"):
        today = fields.Date.context_today(self.env.user)
        project = self.env["yorkjaya.project"].create(
            {
                "name": f"Instalasi Chiller {po_code}",
                "po_number": po_code,
                "client_name": "PT Nusantara Manufaktur",
                "contract_value": 100000000.0,
                "start_date": today - timedelta(days=10),
                "deadline_date": today + timedelta(days=20),
                "manager_id": self.user_manager.id,
                "state": "in_progress",
            }
        )
        task = self.env["yorkjaya.task"].create(
            {
                "name": "Pemasangan Unit Chiller & Pipa",
                "project_id": project.id,
                "supervisor_id": self.user_supervisor.id,
                "deadline_date": today + timedelta(days=10),
                "progress_percent": 100.0,
                "state": "qc_ready",
            }
        )
        self.env["yorkjaya.qc.result"].create(
            {
                "task_id": task.id,
                "item_name": "Uji fungsi unit",
                "acceptance_criteria": "Unit beroperasi normal tanpa alarm",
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
                "supervisor_id": self.user_supervisor.id,
                "work_summary": "Instalasi unit chiller dan jaringan pipa utama telah selesai.",
            }
        )
        bapp.action_submit_to_customer()
        return project, task, bapp

    def test_01_bapp_rejection_wizard_and_full_revision_cycle(self):
        """FR-12 / UC-10: Penolakan BAPP membuat butir revisi, wajib QC ulang sebelum BAPP revisi."""
        project, task, bapp_v1 = self._setup_project_and_submitted_bapp("PO-05-2026-001")
        today = fields.Date.context_today(self.env.user)

        wizard = (
            self.env["yorkjaya.bapp.reject.wizard"]
            .with_user(self.user_supervisor)
            .create(
                {
                    "bapp_id": bapp_v1.id,
                    "customer_representative": "Ir. Hendra Wijaya",
                    "customer_response_date": today,
                    "rejection_notes": "Insulasi pipa chilled water kurang rapat\nLabel identifikasi valve belum terpasang",
                }
            )
        )
        wizard.action_confirm_reject()

        self.assertEqual(bapp_v1.acceptance_status, "rejected")
        self.assertEqual(task.state, "working")
        self.assertEqual(bapp_v1.followup_count, 2)
        self.assertFalse(bapp_v1.all_revisions_completed)

        with self.assertRaises(UserError):
            bapp_v1.action_resubmit_after_revision()

        for rev in bapp_v1.followup_ids:
            rev.write(
                {
                    "pic_user_id": self.user_supervisor.id,
                    "deadline_date": today + timedelta(days=3),
                }
            )
            rev.with_user(self.user_manager).action_assign_pic()
            with self.assertRaises(ValidationError):
                rev.with_user(self.user_supervisor).action_mark_fixed()

            rev.with_user(self.user_supervisor).write(
                {"repair_notes": f"Perbaikan fisik selesai untuk: {rev.item_to_fix}"}
            )
            rev.with_user(self.user_supervisor).action_mark_fixed()
            self.assertEqual(rev.fix_status, "fixed")

        self.assertEqual(task.state, "qc_ready")

        qc_items = self.env["yorkjaya.qc.result"].search([("task_id", "=", task.id)])
        qc_items.write({"result_status": "pass", "is_verified": True})

        for rev in bapp_v1.followup_ids:
            with self.assertRaises(AccessError):
                rev.with_user(self.user_supervisor).action_verify_re_qc()
            rev.with_user(self.user_manager).write(
                {"re_qc_notes": "Hasil perbaikan lulus inspeksi QC ulang."}
            )
            rev.with_user(self.user_manager).action_verify_re_qc()
            self.assertEqual(rev.fix_status, "verified")
            self.assertTrue(rev.re_qc_passed)

        self.assertTrue(bapp_v1.all_revisions_completed)

        with self.assertRaises(UserError):
            bapp_v1.with_user(self.user_supervisor).action_resubmit_after_revision()

        task.with_user(self.user_supervisor).action_complete_qc()
        self.assertEqual(task.state, "approved")

        bapp_v1.with_user(self.user_supervisor).action_resubmit_after_revision()
        bapp_v2 = task.bapp_ids.filtered(lambda b: b.id != bapp_v1.id)
        self.assertEqual(len(bapp_v2), 1)
        self.assertEqual(bapp_v2.revision_count, 2)
        self.assertEqual(bapp_v2.acceptance_status, "draft")
        self.assertTrue(bapp_v2.qc_line_ids)

        bapp_v2.with_user(self.user_supervisor).action_submit_to_customer()
        self.assertEqual(bapp_v2.acceptance_status, "submitted")
        self.assertEqual(project.dashboard_status, "waiting_bapp")

    def test_02_auto_draft_invoice_security_and_final_payment_flow(self):
        """FR-07 / UC-11: Persetujuan BAPP membentuk Draft Invoice idempoten & terisolasi dari Supervisor."""
        project, _task, bapp = self._setup_project_and_submitted_bapp("PO-05-2026-002")
        today = fields.Date.context_today(self.env.user)

        bapp.write(
            {
                "customer_representative": "Ibu Ratna Sari",
                "customer_response_date": today,
                "signed_bapp_file": base64.b64encode(b"%PDF-1.4 signed bapp 002"),
                "signed_bapp_filename": "BAPP_002_TTD.pdf",
            }
        )
        bapp.action_record_approved()
        self.assertEqual(bapp.acceptance_status, "approved")

        invoices = self.env["yorkjaya.invoice"].search([("bapp_id", "=", bapp.id)])
        self.assertEqual(len(invoices), 1)
        inv = invoices[0]
        self.assertEqual(inv.state, "draft")
        self.assertEqual(inv.amount_untaxed, 100000000.0)
        self.assertEqual(inv.amount_tax, 11000000.0)
        self.assertEqual(inv.amount_total, 111000000.0)

        inv_again = self.env["yorkjaya.invoice"].create_draft_from_bapp(bapp)
        self.assertEqual(inv_again.id, inv.id)

        with self.assertRaises(AccessError):
            inv.with_user(self.user_supervisor).read(["amount_total"])

        with self.assertRaises(AccessError):
            inv.with_user(self.user_manager).action_confirm_invoice()

        with self.assertRaises(UserError):
            inv.with_user(self.user_finance).action_print_invoice_pdf()

        with self.assertRaises(UserError):
            inv.with_user(self.user_finance).write({"state": "paid"})

        inv.with_user(self.user_finance).action_confirm_invoice()
        self.assertEqual(inv.state, "posted")
        self.assertEqual(inv.confirmed_by_id, self.user_finance)
        self.assertEqual(project.state, "invoiced")

        with self.assertRaises(AccessError):
            inv.with_user(self.user_finance).unlink()
        with self.assertRaisesRegex(UserError, "jejak audit"):
            inv.with_user(self.user_admin).unlink()

        inv.with_user(self.user_finance).write({"payment_reference": "TRF-MANDIRI-20261130"})
        inv.with_user(self.user_finance).action_mark_paid()
        self.assertEqual(inv.state, "paid")
        self.assertEqual(inv.payment_status, "paid")
        self.assertEqual(project.state, "done")
        self.assertEqual(project.invoice_paid_count, 1)

    def test_03_invoice_validation_constraints(self):
        """Menguji constraint validasi tanggal, PPN, status BAPP, dan rincian baris invoice."""
        project, _task, unapproved_bapp = self._setup_project_and_submitted_bapp("PO-05-2026-003")
        today = fields.Date.context_today(self.env.user)

        with self.assertRaises(ValidationError):
            self.env["yorkjaya.invoice"].create(
                {
                    "project_id": project.id,
                    "bapp_id": unapproved_bapp.id,
                    "invoice_date": today,
                    "due_date": today + timedelta(days=14),
                }
            )

        unapproved_bapp.write(
            {
                "customer_representative": "Bapak Dedi",
                "customer_response_date": today,
                "signed_bapp_file": base64.b64encode(b"%PDF-1.4 signed bapp 003"),
                "signed_bapp_filename": "BAPP_003_TTD.pdf",
            }
        )
        unapproved_bapp.action_record_approved()
        inv = self.env["yorkjaya.invoice"].search([("bapp_id", "=", unapproved_bapp.id)], limit=1)

        with self.assertRaises(ValidationError):
            inv.write({"due_date": today - timedelta(days=1)})

        with self.assertRaises(ValidationError):
            inv.write({"tax_percent": 150.0})

    def test_04_multi_task_project_not_finished_after_first_invoice(self):
        """Proyek dengan lebih dari satu task tidak boleh 'Penagihan/Selesai' sebelum semua task ditagih."""
        project, _task, bapp = self._setup_project_and_submitted_bapp("PO-05-2026-004")
        today = fields.Date.context_today(self.env.user)
        self.env["yorkjaya.task"].create(
            {
                "name": "Tahap 2 - Insulasi Pipa",
                "project_id": project.id,
                "supervisor_id": self.user_supervisor.id,
                "deadline_date": today + timedelta(days=12),
            }
        )
        bapp.write(
            {
                "customer_representative": "Bapak Joko",
                "customer_response_date": today,
                "signed_bapp_file": base64.b64encode(b"%PDF-1.4 signed bapp 004"),
                "signed_bapp_filename": "BAPP_004_TTD.pdf",
            }
        )
        bapp.action_record_approved()
        inv = self.env["yorkjaya.invoice"].search([("bapp_id", "=", bapp.id)], limit=1)
        inv.with_user(self.user_finance).action_confirm_invoice()
        self.assertEqual(inv.state, "posted")
        self.assertEqual(project.state, "in_progress")
        inv.with_user(self.user_finance).action_mark_paid()
        self.assertEqual(inv.state, "paid")
        self.assertEqual(project.state, "in_progress")
import base64
from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged("post_install", "-at_install")
class TestRevisionInvoice(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.today = fields.Date.context_today(cls.env["yorkjaya.project"])
        users_model = cls.env["res.users"].with_context(no_reset_password=True)

        cls.manager = users_model.create(
            {
                "name": "Project Manager Yorkjaya",
                "login": "ymb_pm_test_o5",
                "email": "pm.o5@yorkjaya.test",
                "groups_id": [(6, 0, [cls.env.ref("yorkjaya_project_qc.group_yorkjaya_manager").id])],
            }
        )
        cls.supervisor = users_model.create(
            {
                "name": "Supervisor Lapangan Yorkjaya",
                "login": "ymb_spv_test_o5",
                "email": "spv.o5@yorkjaya.test",
                "groups_id": [(6, 0, [cls.env.ref("yorkjaya_project_qc.group_yorkjaya_user").id])],
            }
        )
        cls.finance = users_model.create(
            {
                "name": "Finance Accounting Yorkjaya",
                "login": "ymb_fin_test_o5",
                "email": "fin.o5@yorkjaya.test",
                "groups_id": [(6, 0, [cls.env.ref("yorkjaya_project_qc.group_yorkjaya_finance").id])],
            }
        )
        cls.director = users_model.create(
            {
                "name": "Direktur Yorkjaya",
                "login": "ymb_dir_test_o5",
                "email": "dir.o5@yorkjaya.test",
                "groups_id": [(6, 0, [cls.env.ref("yorkjaya_project_qc.group_yorkjaya_director").id])],
            }
        )

    def _setup_project_and_submitted_bapp(self, po_number, contract_value=150_000_000.0):
        project = self.env["yorkjaya.project"].with_user(self.manager).create(
            {
                "name": f"Instalasi Chiller Gedung {po_number}",
                "po_number": po_number,
                "client_name": "PT Graha Nusantara",
                "work_type": "instalasi",
                "contract_value": contract_value,
                "start_date": self.today - timedelta(days=5),
                "deadline_date": self.today + timedelta(days=20),
                "manager_id": self.manager.id,
            }
        )
        project.action_start_project()
        task = self.env["yorkjaya.task"].with_user(self.manager).create(
            {
                "name": "Instalasi Pipa & Insulasi Chiller",
                "project_id": project.id,
                "supervisor_id": self.supervisor.id,
                "deadline_date": self.today + timedelta(days=10),
            }
        )
        task.with_user(self.supervisor).action_start_work()
        task.with_user(self.supervisor).write({"progress_percent": 100.0})
        task.with_user(self.supervisor).action_ready_qc()
        project.with_user(self.manager).action_submit_qc()

        if "yorkjaya.qc.result" in self.env:
            self.env["yorkjaya.qc.result"].create(
                {
                    "task_id": task.id,
                    "item_name": "Uji Tekanan Nitrogen 24 Jam",
                    "acceptance_criteria": "Tekanan stabil tanpa kebocoran",
                    "is_mandatory": True,
                    "result_status": "pass",
                    "is_verified": True,
                }
            )
        else:
            task.with_user(self.supervisor).action_approve_qc()

        bapp_action = task.with_user(self.supervisor).action_open_or_generate_bapp()
        bapp = self.env["yorkjaya.bapp"].browse(bapp_action["res_id"])
        bapp.with_user(self.supervisor).action_submit_to_customer()
        return project, task, bapp

    # ------------------------------------------------------------------
    # FR-12 / F-10 / UC-10: Alur Penolakan BAPP -> Perbaikan -> QC Ulang
    # ------------------------------------------------------------------
    def test_01_bapp_rejection_wizard_and_full_revision_cycle(self):
        project, task, bapp = self._setup_project_and_submitted_bapp("PO-O5-2026-001")
        self.assertTrue(bapp.name.startswith("BAPP/"))
        self.assertEqual(bapp.acceptance_status, "submitted")

        # Validasi: wizard menolak input alasan penolakan kosong
        bad_wizard = (
            self.env["yorkjaya.bapp.reject.wizard"]
            .with_user(self.supervisor)
            .with_context(active_model="yorkjaya.bapp", active_id=bapp.id)
            .create(
                {
                    "customer_representative": "Hendra Wijaya",
                    "rejection_notes": "   ",
                }
            )
        )
        with self.assertRaises(ValidationError):
            bad_wizard.action_confirm_reject()

        # Supervisor mencatat penolakan BAPP dengan 2 butir perbaikan melalui wizard
        wizard = (
            self.env["yorkjaya.bapp.reject.wizard"]
            .with_user(self.supervisor)
            .with_context(active_model="yorkjaya.bapp", active_id=bapp.id)
            .create(
                {
                    "customer_representative": "Hendra Wijaya",
                    "customer_response_date": self.today,
                    "rejection_notes": (
                        "1. Sambungan insulasi pipa area shaft belum tertutup rapat\n"
                        "2. Nameplate penandaan valve utama belum terpasang"
                    ),
                }
            )
        )
        wizard.action_confirm_reject()

        self.assertEqual(bapp.acceptance_status, "rejected")
        self.assertEqual(task.state, "working")
        self.assertEqual(project.state, "in_progress")
        self.assertEqual(len(bapp.followup_ids), 2)
        self.assertTrue(all(rev.code.startswith("REV/") for rev in bapp.followup_ids))
        self.assertTrue(all(rev.fix_status == "open" for rev in bapp.followup_ids))

        # Notifikasi aktivitas harus terjadwal ke Project Manager
        pm_activities = bapp.activity_ids.filtered(lambda a: a.user_id == self.manager)
        self.assertEqual(len(pm_activities), 1)

        # Supervisor tidak berhak menetapkan PIC & tenggat (hanya Manager)
        rev_1, rev_2 = bapp.followup_ids[0], bapp.followup_ids[1]
        with self.assertRaises(AccessError):
            rev_1.with_user(self.supervisor).action_assign_pic()

        # Project Manager menetapkan PIC & batas waktu perbaikan pada seluruh butir
        for rev in bapp.followup_ids:
            rev.with_user(self.manager).write(
                {
                    "pic_user_id": self.supervisor.id,
                    "deadline_date": self.today + timedelta(days=3),
                }
            )
            rev.with_user(self.manager).action_assign_pic()
            self.assertEqual(rev.fix_status, "assigned")
            self.assertEqual(rev.assigned_by_id, self.manager)
            spv_act = rev.activity_ids.filtered(lambda a: a.user_id == self.supervisor)
            self.assertEqual(len(spv_act), 1)

        # Belum boleh mengajukan BAPP revisi baru sebelum perbaikan & QC ulang selesai
        with self.assertRaises(UserError):
            bapp.with_user(self.supervisor).action_resubmit_after_revision()

        # Supervisor wajib mengisi catatan hasil perbaikan sebelum menandai selesai
        with self.assertRaises(ValidationError):
            rev_1.with_user(self.supervisor).action_mark_fixed()

        dummy_photo = base64.b64encode(b"fake-jpeg-repair-evidence")
        rev_1.with_user(self.supervisor).write(
            {
                "repair_notes": "Sambungan insulasi telah ditutup ulang dengan armaflex & aluminium tape.",
                "repair_photo": dummy_photo,
                "repair_photo_filename": "perbaikan_insulasi.jpg",
            }
        )
        rev_1.with_user(self.supervisor).action_mark_fixed()
        self.assertEqual(rev_1.fix_status, "fixed")
        # Task masih working karena rev_2 belum selesai
        self.assertEqual(task.state, "working")

        rev_2.with_user(self.supervisor).write(
            {
                "repair_notes": "Nameplate akrilik telah dipasang pada seluruh valve utama.",
                "repair_photo": dummy_photo,
                "repair_photo_filename": "perbaikan_valve.jpg",
            }
        )
        rev_2.with_user(self.supervisor).action_mark_fixed()
        self.assertEqual(rev_2.fix_status, "fixed")
        # Seluruh butir selesai diperbaiki -> otomatis siap QC ulang
        self.assertEqual(task.state, "qc_ready")
        self.assertEqual(project.state, "qc_review")

        # Jika modul QC Orang 3 ada, verifikasi ulang item QC terlebih dahulu
        if "yorkjaya.qc.result" in self.env:
            qc_items = self.env["yorkjaya.qc.result"].search([("task_id", "=", task.id)])
            qc_items.write({"result_status": "pass", "is_verified": True})

        # Verifikasi lulus QC ulang pada kedua butir revisi
        for rev in bapp.followup_ids:
            rev.with_user(self.supervisor).write({"re_qc_notes": "Telah diperiksa ulang dan sesuai spesifikasi PO."})
            rev.with_user(self.supervisor).action_verify_re_qc()
            self.assertEqual(rev.fix_status, "verified")
            self.assertTrue(rev.re_qc_passed)

        self.assertTrue(bapp.all_revisions_completed)
        self.assertEqual(task.state, "approved")

        # Terbitkan BAPP revisi ke-2 setelah seluruh perbaikan terverifikasi QC ulang
        resubmit_action = bapp.with_user(self.supervisor).action_resubmit_after_revision()
        bapp_rev2 = self.env["yorkjaya.bapp"].browse(resubmit_action["res_id"])
        self.assertNotEqual(bapp_rev2.id, bapp.id)
        self.assertEqual(bapp_rev2.revision_count, 2)
        self.assertEqual(bapp_rev2.acceptance_status, "draft")

    # ------------------------------------------------------------------
    # FR-07 / F-11 / UC-11: Auto-Generate Draft Invoice & Konfirmasi Final
    # ------------------------------------------------------------------
    def test_02_auto_draft_invoice_security_and_final_payment_flow(self):
        project, _task, bapp = self._setup_project_and_submitted_bapp(
            "PO-O5-2026-002", contract_value=200_000_000.0
        )

        # Supervisor mencatat persetujuan BAPP beserta unggahan file TTD pelanggan
        bapp.with_user(self.supervisor).write(
            {
                "customer_representative": "Ir. Budi Santoso",
                "customer_response_date": self.today,
                "signed_bapp_file": base64.b64encode(b"%PDF-1.4 signed bapp document"),
                "signed_bapp_filename": "BAPP_Signed_PO_002.pdf",
            }
        )
        bapp.with_user(self.supervisor).action_record_approved()
        self.assertEqual(bapp.acceptance_status, "approved")

        # Draft Invoice wajib terbentuk otomatis walaupun dipicu oleh aksi Supervisor
        invoice = self.env["yorkjaya.invoice"].sudo().search([("bapp_id", "=", bapp.id)], limit=1)
        self.assertTrue(invoice.exists(), "Draft Invoice harus terbentuk otomatis saat BAPP disetujui.")
        self.assertTrue(invoice.name.startswith("INV/"))
        self.assertEqual(invoice.state, "draft")
        self.assertEqual(invoice.payment_status, "unpaid")
        self.assertEqual(invoice.po_number, "PO-O5-2026-002")
        self.assertEqual(invoice.client_name, "PT Graha Nusantara")
        self.assertAlmostEqual(invoice.amount_untaxed, 200_000_000.0)
        self.assertAlmostEqual(invoice.amount_tax, 22_000_000.0)
        self.assertAlmostEqual(invoice.amount_total, 222_000_000.0)

        # Idempoten: pemanggilan ulang tidak boleh menggandakan Draft Invoice
        same_invoice = self.env["yorkjaya.invoice"].create_draft_from_bapp(bapp)
        self.assertEqual(same_invoice.id, invoice.id)
        self.assertEqual(self.env["yorkjaya.invoice"].sudo().search_count([("bapp_id", "=", bapp.id)]), 1)

        # Aktivitas pengingat terbentuk untuk staf Finance & Accounting
        fin_activities = invoice.activity_ids.filtered(lambda a: a.user_id == self.finance)
        self.assertEqual(len(fin_activities), 1)

        # Isolasi Hak Akses (FR-06 & FR-07): Supervisor dilarang membaca data Invoice
        with self.assertRaises(AccessError):
            self.env["yorkjaya.invoice"].with_user(self.supervisor).browse(invoice.id).read(["amount_total"])

        # Project Manager & Direktur boleh memantau (read), tetapi tidak boleh menerbitkan Invoice Final
        read_data = self.env["yorkjaya.invoice"].with_user(self.manager).browse(invoice.id).read(["state"])
        self.assertEqual(read_data[0]["state"], "draft")
        with self.assertRaises(AccessError):
            invoice.with_user(self.manager).action_confirm_invoice()

        # Draft Invoice belum boleh dicetak sebagai PDF Invoice resmi
        with self.assertRaises(UserError):
            invoice.with_user(self.finance).action_print_invoice_pdf()

        # Finance & Accounting mengonfirmasi Draft Invoice menjadi Invoice Final
        invoice.with_user(self.finance).action_confirm_invoice()
        self.assertEqual(invoice.state, "posted")
        self.assertEqual(invoice.confirmed_by_id, self.finance)
        self.assertEqual(project.state, "invoiced")

        # Cetakan QWeb PDF tersedia untuk Invoice Final
        report_action = invoice.with_user(self.finance).action_print_invoice_pdf()
        self.assertEqual(report_action.get("type"), "ir.actions.report")
        self.assertEqual(
            report_action.get("report_name"),
            "yorkjaya_project_qc.report_yorkjaya_invoice_document",
        )

        # Invoice Final tidak boleh dihapus
        with self.assertRaises((AccessError, UserError)):
            invoice.with_user(self.finance).unlink()

        # Finance & Accounting mencatat pelunasan Invoice
        invoice.with_user(self.finance).write({"payment_reference": "TRF-BCA-20261129-998"})
        invoice.with_user(self.finance).action_mark_paid()
        self.assertEqual(invoice.state, "paid")
        self.assertEqual(invoice.payment_status, "paid")
        self.assertEqual(project.state, "done")

    def test_03_invoice_validation_constraints(self):
        project, _task, unapproved_bapp = self._setup_project_and_submitted_bapp("PO-O5-2026-003")

        # Dilarang membuat Invoice untuk BAPP yang belum berstatus Disetujui
        with self.assertRaises(ValidationError):
            self.env["yorkjaya.invoice"].with_user(self.finance).create(
                {
                    "project_id": project.id,
                    "bapp_id": unapproved_bapp.id,
                    "invoice_date": self.today,
                    "due_date": self.today + timedelta(days=14),
                }
            )

        unapproved_bapp.with_user(self.supervisor).write(
            {
                "customer_representative": "Dewi Lestari",
                "signed_bapp_file": base64.b64encode(b"%PDF-1.4 signed"),
                "signed_bapp_filename": "signed.pdf",
            }
        )
        unapproved_bapp.with_user(self.supervisor).action_record_approved()
        invoice = self.env["yorkjaya.invoice"].sudo().search([("bapp_id", "=", unapproved_bapp.id)], limit=1)

        # Validasi tanggal jatuh tempo < tanggal invoice & nilai baris tidak valid
        with self.assertRaises(ValidationError):
            invoice.with_user(self.finance).write({"due_date": self.today - timedelta(days=2)})

        with self.assertRaises(ValidationError):
            invoice.line_ids[0].with_user(self.finance).write({"quantity": 0.0})

        with self.assertRaises(ValidationError):
            invoice.line_ids[0].with_user(self.finance).write({"unit_price": -5000.0})

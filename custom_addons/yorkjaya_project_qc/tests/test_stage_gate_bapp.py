import base64
from datetime import timedelta

from odoo import fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests.common import TransactionCase, tagged


@tagged("post_install", "-at_install", "yorkjaya_project_qc")
class TestStageGateBapp(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        today = fields.Date.context_today(cls.env["yorkjaya.project"])
        cls.project = cls.env["yorkjaya.project"].create(
            {
                "name": "Instalasi VRF Gedung Graha Sentosa",
                "po_number": "PO-2026-BAPP-001",
                "client_name": "PT Graha Sentosa",
                "site_location": "Gedung Graha Sentosa, Lantai 1",
                "start_date": today,
                "deadline_date": today + timedelta(days=14),
            }
        )
        cls.task = cls.env["yorkjaya.task"].create(
            {
                "name": "Instalasi Unit Indoor VRF Lantai 1",
                "project_id": cls.project.id,
                "supervisor_id": cls.env.user.id,
                "deadline_date": today + timedelta(days=7),
                "progress_percent": 80.0,
                "state": "working",
            }
        )

    def test_01_stage_gate_blocks_when_qc_missing_or_failed(self):
        """FR-09: Memastikan pengajuan BAPP diblokir jika QC belum ada / belum lulus."""
        self.task.write({"progress_percent": 80.0, "state": "working"})

        with self.assertRaises(UserError):
            self.task.action_open_or_generate_bapp()
        with self.assertRaises(UserError):
            self.task.write({"state": "bapp_submitted"})

        self.task.write({"progress_percent": 100.0, "state": "qc_ready"})

        # Belum ada butir QC sama sekali -> tetap diblokir
        with self.assertRaises(UserError):
            self.task.action_open_or_generate_bapp()

        qc_item = self.env["yorkjaya.qc.result"].create(
            {
                "task_id": self.task.id,
                "item_name": "Uji fungsi unit",
                "acceptance_criteria": "Unit beroperasi normal",
                "is_mandatory": True,
                "result_status": "fail",
                "is_verified": False,
            }
        )
        with self.assertRaises(UserError):
            self.task.action_open_or_generate_bapp()

        # Luluskan dan verifikasi item QC, tetapi belum klik Selesai Pemeriksaan QC (masih qc_ready) -> tetap diblokir
        qc_item.write({"result_status": "pass", "is_verified": True})
        with self.assertRaises(UserError):
            self.task.action_open_or_generate_bapp()

        # Selesaikan pemeriksaan QC sehingga state menjadi 'approved' (Lolos QC) -> BAPP dapat dibuat & diajukan
        self.task.action_complete_qc()
        self.assertEqual(self.task.state, "approved")

        action = self.task.action_open_or_generate_bapp()
        bapp = self.env["yorkjaya.bapp"].browse(action["res_id"])
        self.assertTrue(bapp.exists())
        self.assertEqual(bapp.acceptance_status, "draft")
        self.assertEqual(bapp.customer_name, "PT Graha Sentosa")
        self.assertEqual(bapp.po_number, "PO-2026-BAPP-001")
        self.assertEqual(bapp.work_location, "Gedung Graha Sentosa, Lantai 1")

        # Task tidak bisa langsung diubah ke bapp_approved sebelum BAPP disetujui
        with self.assertRaises(UserError):
            self.task.write({"state": "bapp_approved"})

        bapp.action_submit_to_customer()
        self.assertEqual(bapp.acceptance_status, "submitted")
        self.assertEqual(self.task.state, "bapp_submitted")

        # BAPP yang sudah diajukan tidak boleh diajukan ulang
        with self.assertRaises(UserError):
            bapp.action_submit_to_customer()

        # Validasi wajib unggah file BAPP TTD saat mencatat disetujui
        bapp.customer_representative = "Bambang Hartono"
        with self.assertRaises(ValidationError):
            bapp.action_record_approved()

        bapp.write(
            {
                "signed_bapp_file": base64.b64encode(b"%PDF-1.4 dummy signed bapp"),
                "signed_bapp_filename": "BAPP_TTD.pdf",
            }
        )
        bapp.action_record_approved()
        self.assertEqual(bapp.acceptance_status, "approved")
        self.assertEqual(self.task.state, "bapp_approved")

        # BAPP approved tidak boleh dikirim ulang (status BAPP dan task tidak boleh berubah)
        with self.assertRaises(UserError):
            bapp.action_submit_to_customer()
        self.assertEqual(bapp.acceptance_status, "approved")
        self.assertEqual(self.task.state, "bapp_approved")
import base64
from odoo.tests.common import TransactionCase, tagged
from odoo.exceptions import UserError, ValidationError


@tagged('post_install', '-at_install', 'yorkjaya_project_qc')
class TestStageGateBapp(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partner = cls.env['res.partner'].create({
            'name': 'PT Graha Sentosa Properti',
        })
        cls.stage_prep = cls.env['project.task.type'].create({'name': 'Persiapan', 'sequence': 1})
        cls.stage_prog = cls.env['project.task.type'].create({'name': 'Pengerjaan', 'sequence': 2})
        cls.stage_qc = cls.env['project.task.type'].create({'name': 'Pemeriksaan QC', 'sequence': 3})
        cls.stage_bapp_sub = cls.env['project.task.type'].create({'name': 'BAPP Diajukan', 'sequence': 4})
        cls.stage_bapp_app = cls.env['project.task.type'].create({'name': 'BAPP Disetujui', 'sequence': 5})

        cls.project = cls.env['project.project'].create({
            'name': 'Instalasi VRF Gedung Graha Sentosa',
            'partner_id': cls.partner.id,
            'po_number': 'PO-GSP/2026/0412',
            'work_location': 'Gedung Graha Sentosa, Jakarta Selatan',
        })
        cls.task = cls.env['project.task'].create({
            'name': 'Instalasi Unit Indoor VRF Lantai 1',
            'project_id': cls.project.id,
            'stage_id': cls.stage_qc.id,
        })
        cls.qc_item_1 = cls.env['yorkjaya.qc.result'].create({
            'task_id': cls.task.id,
            'item_name': 'Uji tekanan pipa refrigeran (nitrogen)',
            'acceptance_criteria': 'Tekanan uji bertahan 24 jam tanpa penurunan',
            'is_mandatory': True,
            'result_status': 'fail',
            'is_verified': False,
        })
        cls.qc_item_2 = cls.env['yorkjaya.qc.result'].create({
            'task_id': cls.task.id,
            'item_name': 'Vakum sistem',
            'acceptance_criteria': 'Mencapai <= 500 micron dan stabil 15 menit',
            'is_mandatory': True,
            'result_status': 'pass',
            'is_verified': False,
        })

    def test_01_stage_gate_blocks_failed_or_unverified_qc(self):
        """FR-09: Memastikan pengajuan BAPP dan perpindahan stage diblokir saat QC gagal/belum verifikasi."""
        with self.assertRaises(UserError):
            self.task.action_open_or_generate_bapp()

        with self.assertRaises(UserError):
            self.task.write({'stage_id': self.stage_bapp_sub.id})

        self.assertEqual(self.task.stage_id, self.stage_qc)

    def test_02_stage_gate_passes_and_bapp_lifecycle(self):
        """FR-09 & FR-05: Luluskan seluruh butir wajib QC -> terbitkan BAPP -> ajukan & setujui BAPP."""
        self.qc_item_1.write({'result_status': 'pass', 'is_verified': True})
        self.qc_item_2.write({'result_status': 'pass', 'is_verified': True})

        action = self.task.action_open_or_generate_bapp()
        bapp = self.env['yorkjaya.bapp'].browse(action['res_id'])
        self.assertTrue(bapp.exists())
        self.assertEqual(bapp.acceptance_status, 'draft')
        self.assertEqual(len(bapp.qc_line_ids), 2)

        # Ajukan BAPP ke pelanggan
        bapp.action_submit_to_customer()
        self.assertEqual(bapp.acceptance_status, 'submitted')
        self.assertEqual(self.task.stage_id, self.stage_bapp_sub)

        # Validasi wajib unggah file BAPP TTD saat mencatat disetujui
        bapp.customer_representative = 'Bambang Hartono'
        with self.assertRaises(ValidationError):
            bapp.action_record_approved()

        # Unggah file dummy dan catat disetujui
        bapp.write({
            'signed_bapp_file': base64.b64encode(b'%PDF-1.4 dummy signed bapp'),
            'signed_bapp_filename': 'BAPP_TTD.pdf',
        })
        bapp.action_record_approved()
        self.assertEqual(bapp.acceptance_status, 'approved')
        self.assertEqual(self.task.stage_id, self.stage_bapp_app)
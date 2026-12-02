"""Unit test F-06 (FR-10 / UC-06) dan F-07 (FR-02 / UC-07)."""

from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, tagged
from odoo.tests.common import TransactionCase


@tagged("post_install", "-at_install", "yorkjaya_project_qc")
class TestQcChecklist(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.today = fields.Date.context_today(cls.env["yorkjaya.project"])
        users = cls.env["res.users"].with_context(no_reset_password=True)
        cls.manager = users.create(
            {
                "name": "Manager QC Uji",
                "login": "ymb_manager_qc_uji",
                "email": "manager.qc.uji@example.com",
                "groups_id": [(6, 0, [cls.env.ref("yorkjaya_project_qc.group_yorkjaya_manager").id])],
            }
        )
        cls.supervisor = users.create(
            {
                "name": "Supervisor QC Uji",
                "login": "ymb_supervisor_qc_uji",
                "email": "supervisor.qc.uji@example.com",
                "groups_id": [(6, 0, [cls.env.ref("yorkjaya_project_qc.group_yorkjaya_supervisor").id])],
            }
        )
        cls.project = cls.env["yorkjaya.project"].create(
            {
                "name": "Insulasi Pipa Chiller Mall Uji",
                "po_number": "PO-UJI-QC-001",
                "client_name": "PT Mall Uji",
                "work_type": "insulasi",
                "start_date": cls.today,
                "deadline_date": cls.today + timedelta(days=14),
                "manager_id": cls.manager.id,
            }
        )
        cls.template = cls.env["yorkjaya.qc.template"].with_user(cls.manager).create(
            {
                "name": "Template Insulasi Uji",
                "sequence": 1,  # lebih kecil dari seed agar menjadi template default
                "work_type": "insulasi",
                "line_ids": [
                    (0, 0, {"sequence": 1, "name": "Ketebalan insulasi", "pass_criteria": "Sesuai PO", "is_mandatory": True}),
                    (0, 0, {"sequence": 2, "name": "Kerapian finishing", "pass_criteria": "Rata, tidak sobek", "is_mandatory": True}),
                    (0, 0, {"sequence": 3, "name": "Label pipa", "pass_criteria": "Terpasang", "is_mandatory": False}),
                ],
            }
        )

    def _create_task(self, with_template=True):
        vals = {
            "name": "Insulasi Pipa Supply Lantai B1",
            "project_id": self.project.id,
            "supervisor_id": self.supervisor.id,
            "deadline_date": self.today + timedelta(days=7),
        }
        if with_template:
            vals["qc_template_id"] = self.template.id
        return self.env["yorkjaya.task"].with_user(self.manager).create(vals)

    def _to_qc_ready(self, task):
        task = task.with_user(self.supervisor)
        task.action_start_work()
        task.action_ready_qc()
        return task

    # ------------------------------------------------------------------
    # F-06: Master Template Checklist QC
    # ------------------------------------------------------------------
    def test_01_template_validation_and_seed(self):
        Template = self.env["yorkjaya.qc.template"].with_user(self.manager)
        with self.assertRaises(ValidationError):
            Template.create({"name": "Template Kosong", "work_type": "instalasi"})
        with self.assertRaises(ValidationError):
            Template.create(
                {
                    "name": "Template Tanpa Kriteria",
                    "work_type": "instalasi",
                    "line_ids": [(0, 0, {"name": "Uji vakum", "pass_criteria": "   "})],
                }
            )
        self.assertEqual(self.template.item_count, 3)
        self.assertEqual(self.template.mandatory_count, 2)
        for xmlid in ("instalasi", "insulasi", "maintenance", "perbaikan"):
            seed = self.env.ref(f"yorkjaya_project_qc.qc_template_{xmlid}")
            self.assertEqual(seed.work_type, xmlid)
            self.assertTrue(seed.line_ids.filtered("is_mandatory"))

    def test_02_only_manager_manages_template(self):
        with self.assertRaises(AccessError):
            self.env["yorkjaya.qc.template"].with_user(self.supervisor).create(
                {
                    "name": "Template Supervisor",
                    "work_type": "maintenance",
                    "line_ids": [(0, 0, {"name": "Cek oli", "pass_criteria": "Level normal"})],
                }
            )
        # Supervisor tetap dapat membaca template sebagai acuan pemeriksaan.
        self.assertEqual(self.template.with_user(self.supervisor).name, "Template Insulasi Uji")

    def test_03_template_applied_on_task_create(self):
        task = self._create_task()
        self.assertEqual(len(task.qc_result_ids), 3)
        self.assertEqual(task.qc_mandatory_count, 2)
        self.assertEqual(set(task.qc_result_ids.mapped("source_type")), {"internal"})
        self.assertEqual(set(task.qc_result_ids.mapped("result_status")), {"pending"})
        self.assertEqual(task.qc_status, "in_progress")
        # Menerapkan ulang tidak menggandakan butir (idempoten).
        task.action_apply_qc_template()
        self.assertEqual(len(task.qc_result_ids), 3)
        # Task tanpa template (dibuat lewat kode) tidak mendapat butir otomatis.
        plain = self._create_task(with_template=False)
        self.assertFalse(plain.qc_result_ids)
        self.assertEqual(plain.qc_status, "none")
        plain.action_apply_qc_template()
        self.assertEqual(plain.qc_template_id, self.template)
        self.assertEqual(len(plain.qc_result_ids), 3)

    def test_04_form_selects_template_by_work_type(self):
        with Form(self.env["yorkjaya.task"].with_user(self.manager)) as form:
            form.project_id = self.project
            self.assertEqual(form.qc_template_id, self.template)
            form.name = "Insulasi Tangki Chilled Water"
            form.supervisor_id = self.supervisor
            form.deadline_date = self.today + timedelta(days=5)
        task = form.record
        self.assertEqual(len(task.qc_result_ids), 3)

    # ------------------------------------------------------------------
    # F-07: Pengisian & Verifikasi Hasil Checklist QC
    # ------------------------------------------------------------------
    def test_05_fill_only_when_qc_ready_and_verify_needs_result(self):
        task = self._create_task()
        item = task.qc_result_ids[0].with_user(self.supervisor)
        with self.assertRaises(UserError):
            item.write({"result_status": "pass"})
        self._to_qc_ready(task)
        with self.assertRaises(ValidationError):
            item.write({"is_verified": True})
        item.write({"result_status": "pass", "is_verified": True})
        self.assertEqual(item.verified_by_id, self.supervisor)
        self.assertTrue(item.verified_at)
        item.write({"is_verified": False})
        self.assertFalse(item.verified_by_id)

    def test_06_failed_item_returns_task_for_fix(self):
        task = self._to_qc_ready(self._create_task())
        thickness, finishing, _label = task.qc_result_ids.with_user(self.supervisor)
        thickness.write({"result_status": "pass", "is_verified": True})
        finishing.write({"result_status": "fail", "is_verified": True})
        self.assertEqual(task.qc_status, "needs_fix")
        with self.assertRaises(UserError):
            task.action_complete_qc()  # butir gagal wajib diberi catatan
        finishing.write({"inspection_notes": "Cladding bergelombang di elbow."})
        task.action_complete_qc()
        self.assertEqual(task.state, "working")
        self.assertEqual(task.qc_round, 2)
        activity = task.activity_ids.filtered(lambda a: a.summary == "Perbaikan hasil QC")
        self.assertEqual(activity.user_id, self.supervisor)
        with self.assertRaises(UserError):
            task.check_stage_gate_qc()

    def test_07_all_mandatory_pass_completes_qc(self):
        task = self._to_qc_ready(self._create_task())
        po_item = (
            self.env["yorkjaya.qc.result"]
            .with_user(self.supervisor)
            .create(
                {
                    "task_id": task.id,
                    "item_name": "Warna cladding sesuai permintaan pelanggan",
                    "acceptance_criteria": "Aluminium cladding silver",
                    "source_type": "po_special",
                    "is_mandatory": True,
                }
            )
        )
        mandatory = task.qc_result_ids.filtered("is_mandatory") - po_item
        mandatory.with_user(self.supervisor).write({"result_status": "pass", "is_verified": True})
        with self.assertRaises(UserError):
            task.action_complete_qc()  # kriteria khusus PO masih pending
        po_item.write({"result_status": "pass", "is_verified": True})
        self.assertEqual(task.qc_status, "passed")
        self.assertEqual(task.qc_mandatory_passed_count, 3)
        task.action_complete_qc()
        self.assertEqual(task.state, "approved")
        # Stage Gate menerima hasil QC; butir opsional yang pending tidak memblokir.
        self.assertTrue(task.check_stage_gate_qc())

    def test_08_supervisor_cannot_unmark_mandatory(self):
        """Stage Gate tidak boleh dilewati lewat RPC dengan mengubah butir wajib template."""
        task = self._to_qc_ready(self._create_task())
        item = task.qc_result_ids[0]
        with self.assertRaises(AccessError):
            item.with_user(self.supervisor).write({"is_mandatory": False})
        with self.assertRaises(AccessError):
            item.with_user(self.supervisor).write({"acceptance_criteria": "Apa saja"})
        self.assertTrue(item.is_mandatory)
        # Supervisor tetap dapat mengisi hasil; Manager dapat mengubah butir.
        item.with_user(self.supervisor).write({"result_status": "pass", "is_verified": True})
        item.with_user(self.manager).write({"is_mandatory": False})
        self.assertFalse(item.is_mandatory)
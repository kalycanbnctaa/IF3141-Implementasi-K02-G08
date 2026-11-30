"""Unit test F-03 (FR-06 / UC-03) dan F-04 (FR-04 / UC-04) — PIC: Orang 2."""

import base64
from datetime import timedelta

from odoo.exceptions import AccessError, ValidationError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase

# 1x1 transparent PNG untuk simulasi foto bukti kerja yang valid
DUMMY_PNG_B64 = base64.b64encode(
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
    b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)


@tagged("post_install", "-at_install", "yorkjaya_project_qc")
class TestSecurityAndProgress(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Project = cls.env["yorkjaya.project"]
        cls.Task = cls.env["yorkjaya.task"]
        cls.ProgressReport = cls.env["yorkjaya.progress.report"]
        cls.today = cls.Task._ymb_today()

        # Ambil seeded users untuk menguji data awal (seed_users_data.xml)
        cls.user_admin = cls.env.ref("yorkjaya_project_qc.user_yorkjaya_admin")
        cls.user_director = cls.env.ref("yorkjaya_project_qc.user_yorkjaya_director")
        cls.user_manager = cls.env.ref("yorkjaya_project_qc.user_yorkjaya_project_manager")
        cls.user_supervisor_a = cls.env.ref("yorkjaya_project_qc.user_yorkjaya_project_supervisor")
        cls.user_supervisor_b = cls.env.ref("yorkjaya_project_qc.user_yorkjaya_field_supervisor")
        cls.user_finance = cls.env.ref("yorkjaya_project_qc.user_yorkjaya_finance")
        cls.tech_1 = cls.env.ref("yorkjaya_project_qc.employee_yorkjaya_tech_1")

        # Dua proyek dan dua task untuk dua supervisor berbeda (uji isolasi data)
        cls.project_a = cls.Project.with_user(cls.user_manager).create(
            {
                "name": "Instalasi Chiller Mall Kelapa Gading",
                "po_number": "PO-SEC-2026-A",
                "client_name": "PT Mall Kelapa Gading",
                "work_type": "instalasi",
                "contract_value": 450000000.0,
                "start_date": cls.today - timedelta(days=5),
                "deadline_date": cls.today + timedelta(days=20),
                "manager_id": cls.user_manager.id,
            }
        )
        cls.project_b = cls.Project.with_user(cls.user_manager).create(
            {
                "name": "Maintenance Chiller Pabrik Cikarang",
                "po_number": "PO-SEC-2026-B",
                "client_name": "PT Industri Cikarang",
                "work_type": "maintenance",
                "contract_value": 125000000.0,
                "start_date": cls.today - timedelta(days=3),
                "deadline_date": cls.today + timedelta(days=15),
                "manager_id": cls.user_manager.id,
            }
        )
        cls.task_a = cls.Task.with_user(cls.user_manager).create(
            {
                "name": "Instalasi Pipa Utama Chiller",
                "project_id": cls.project_a.id,
                "supervisor_id": cls.user_supervisor_a.id,
                "technician_ids": [(6, 0, [cls.tech_1.id])],
                "deadline_date": cls.today + timedelta(days=10),
            }
        )
        cls.task_b = cls.Task.with_user(cls.user_manager).create(
            {
                "name": "Overhaul Kompresor Chiller #2",
                "project_id": cls.project_b.id,
                "supervisor_id": cls.user_supervisor_b.id,
                "deadline_date": cls.today + timedelta(days=8),
            }
        )

    def _photo_vals(self, caption="Pemasangan pipa chiller selesai 50%", stage="during", image=None):
        return (
            0,
            0,
            {
                "photo_stage": stage,
                "caption": caption,
                "image": image if image is not None else DUMMY_PNG_B64,
                "image_filename": "bukti_kerja.png",
            },
        )

    # ==================================================================
    # F-03 / FR-06 / UC-03: Seed Users & RBAC Hak Akses Antar-Role
    # ==================================================================
    def test_01_seed_users_and_technicians_exist(self):
        """Pastikan akun seed tiap role dan data teknisi non-akun termuat."""
        self.assertEqual(self.user_admin.login, "admin.ymb@yorkjaya.com")
        self.assertEqual(self.user_director.login, "direktur@yorkjaya.com")
        self.assertEqual(self.user_manager.login, "pm@yorkjaya.com")
        self.assertEqual(self.user_supervisor_a.login, "psup@yorkjaya.com")
        self.assertEqual(self.user_supervisor_b.login, "fsup@yorkjaya.com")
        self.assertEqual(self.user_finance.login, "finance@yorkjaya.com")
        # Teknisi tidak memiliki akun login Odoo (OW-02 / Batasan MS 2)
        self.assertFalse(self.tech_1.user_id)

    def test_02_supervisor_isolated_to_assigned_tasks_and_blocked_from_sensitive_data(self):
        """FR-06 / QR-2: Supervisor hanya melihat proyek/task miliknya dan diblokir dari nilai kontrak."""
        # Supervisor A dapat membaca proyek & task miliknya
        self.assertEqual(self.project_a.with_user(self.user_supervisor_a).name, self.project_a.name)
        self.assertEqual(self.task_a.with_user(self.user_supervisor_a).name, self.task_a.name)
        self.assertEqual(self.task_a.with_user(self.user_supervisor_a).technician_ids, self.tech_1)

        # Supervisor A diblokir membaca proyek & task milik Supervisor B (record rule)
        with self.assertRaises(AccessError):
            self.project_b.with_user(self.user_supervisor_a).read(["name"])
        with self.assertRaises(AccessError):
            self.task_b.with_user(self.user_supervisor_a).read(["name"])

        # Supervisor tidak dapat membaca/mengubah nominal nilai kontrak (QR-2 & II.1.6)
        self.assertNotIn(
            "contract_value",
            self.Project.with_user(self.user_supervisor_a).fields_get(),
        )
        with self.assertRaises(AccessError):
            self.project_a.with_user(self.user_supervisor_a).read(["contract_value"])

        # Supervisor tidak dapat membuat/mengubah/menghapus proyek
        with self.assertRaises(AccessError):
            self.Project.with_user(self.user_supervisor_a).create(
                {
                    "name": "Proyek Ilegal",
                    "po_number": "PO-ILEGAL-1",
                    "client_name": "PT X",
                    "start_date": self.today,
                    "deadline_date": self.today + timedelta(days=5),
                }
            )
        with self.assertRaises(AccessError):
            self.project_a.with_user(self.user_supervisor_a).write({"name": "Diubah Supervisor"})
        with self.assertRaises(AccessError):
            self.project_a.with_user(self.user_supervisor_a).action_start_project()

        # Supervisor tidak dapat membuat/menghapus task atau mengubah data penugasan (UC-02)
        with self.assertRaises(AccessError):
            self.Task.with_user(self.user_supervisor_a).create(
                {
                    "name": "Task Ilegal",
                    "project_id": self.project_a.id,
                    "supervisor_id": self.user_supervisor_a.id,
                    "deadline_date": self.today + timedelta(days=3),
                }
            )
        with self.assertRaises(AccessError):
            self.task_a.with_user(self.user_supervisor_a).unlink()
        with self.assertRaises(AccessError):
            self.task_a.with_user(self.user_supervisor_a).write(
                {"deadline_date": self.today + timedelta(days=30)}
            )

        # Menu Dashboard dan Pengaturan Pengguna tersembunyi untuk Supervisor
        visible_menus = self.env["ir.ui.menu"].with_user(self.user_supervisor_a)._visible_menu_ids()
        self.assertNotIn(self.env.ref("yorkjaya_project_qc.menu_yorkjaya_dashboard").id, visible_menus)
        self.assertNotIn(self.env.ref("yorkjaya_project_qc.menu_yorkjaya_users").id, visible_menus)

    def test_03_finance_read_only_operational_and_can_read_contract_value(self):
        """FR-06: Finance & Accounting dapat membaca PO/nilai kontrak, tetapi read-only pada operasional."""
        proj_data = self.project_a.with_user(self.user_finance).read(["name", "contract_value"])
        self.assertEqual(proj_data[0]["contract_value"], 450000000.0)
        self.assertEqual(self.project_b.with_user(self.user_finance).name, self.project_b.name)

        # Diblokir mengubah proyek, task, atau membuat laporan progres
        with self.assertRaises(AccessError):
            self.project_a.with_user(self.user_finance).write({"name": "Ubah oleh Finance"})
        with self.assertRaises(AccessError):
            self.task_a.with_user(self.user_finance).write({"progress_percent": 50.0})
        self.task_a.with_user(self.user_supervisor_a).action_start_work()
        with self.assertRaises(AccessError):
            self.ProgressReport.with_user(self.user_finance).create(
                {
                    "name": "Progres Ilegal Finance",
                    "task_id": self.task_a.id,
                    "progress_percent": 20.0,
                    "activity_description": "Tidak berhak",
                    "photo_ids": [self._photo_vals()],
                }
            )
        # Menu Dashboard & Pengaturan Pengguna tersembunyi untuk Finance
        visible_menus = self.env["ir.ui.menu"].with_user(self.user_finance)._visible_menu_ids()
        self.assertNotIn(self.env.ref("yorkjaya_project_qc.menu_yorkjaya_dashboard").id, visible_menus)
        self.assertNotIn(self.env.ref("yorkjaya_project_qc.menu_yorkjaya_users").id, visible_menus)

    def test_04_manager_cannot_input_field_progress_or_manage_users(self):
        """FR-06 / OW-02: Manager mengelola proyek/task & baca progres, tapi tidak menginput progres lapangan."""
        proj_data = self.project_a.with_user(self.user_manager).read(["contract_value"])
        self.assertEqual(proj_data[0]["contract_value"], 450000000.0)

        self.task_a.with_user(self.user_supervisor_a).action_start_work()
        with self.assertRaises(AccessError):
            self.ProgressReport.with_user(self.user_manager).create(
                {
                    "name": "Progres oleh Manager",
                    "task_id": self.task_a.id,
                    "progress_percent": 30.0,
                    "activity_description": "Hanya Supervisor yang menginput lapangan",
                    "photo_ids": [self._photo_vals()],
                }
            )
        # Manager tidak dapat mengelola akun pengguna (hanya Admin Internal)
        with self.assertRaises(AccessError):
            self.env["res.users"].with_user(self.user_manager).create(
                {"name": "User Ilegal", "login": "ilegal_pm@yorkjaya.com"}
            )

    def test_05_director_read_only_operational_and_blocked_from_contract_value(self):
        """FR-06 / II.1.8: Direktur memantau dashboard & memberi arahan, tapi tidak ubah data operasional."""
        visible_menus = self.env["ir.ui.menu"].with_user(self.user_director)._visible_menu_ids()
        self.assertIn(self.env.ref("yorkjaya_project_qc.menu_yorkjaya_dashboard").id, visible_menus)
        self.assertNotIn(self.env.ref("yorkjaya_project_qc.menu_yorkjaya_users").id, visible_menus)

        # Direktur dapat membaca seluruh proyek & task
        self.assertEqual(len(self.Project.with_user(self.user_director).search([("id", "in", [self.project_a.id, self.project_b.id])])), 2)

        # Direktur tidak dapat melihat contract_value
        with self.assertRaises(AccessError):
            self.project_a.with_user(self.user_director).read(["contract_value"])

        # Direktur tidak dapat mengubah data operasional proyek, task, atau membuat proyek baru
        with self.assertRaises(AccessError):
            self.project_a.with_user(self.user_director).write({"name": "Diubah Direktur"})
        with self.assertRaises(AccessError):
            self.project_a.with_user(self.user_director).unlink()
        with self.assertRaises(AccessError):
            self.task_a.with_user(self.user_director).write({"progress_percent": 90.0})

        # Namun Direktur tetap dapat memberi arahan melalui wizard resmi
        wizard = (
            self.env["yorkjaya.director.note.wizard"]
            .with_user(self.user_director)
            .with_context(active_model="yorkjaya.project", active_id=self.project_a.id)
            .create({"note": "Pastikan kerapian insulasi sebelum inspeksi QC."})
        )
        wizard.action_confirm()
        self.assertIn("kerapian insulasi", self.project_a.director_notes)

    def test_06_admin_internal_manages_users_without_financial_access(self):
        """FR-06 / UC-03 / A-05: Admin Internal mengelola akun & hak akses, tidak otomatis lihat nilai kontrak."""
        visible_menus = self.env["ir.ui.menu"].with_user(self.user_admin)._visible_menu_ids()
        self.assertIn(self.env.ref("yorkjaya_project_qc.menu_yorkjaya_users").id, visible_menus)

        # Admin Internal dapat membuat akun baru dan menetapkan grup jabatan (UC-03)
        new_user = (
            self.env["res.users"]
            .with_user(self.user_admin)
            .with_context(no_reset_password=True)
            .create(
                {
                    "name": "Supervisor Baru Uji",
                    "login": "sup.baru.uji@yorkjaya.com",
                    "groups_id": [
                        (
                            6,
                            0,
                            [
                                self.env.ref("base.group_user").id,
                                self.env.ref("yorkjaya_project_qc.group_yorkjaya_supervisor").id,
                            ],
                        )
                    ],
                }
            )
        )
        self.assertTrue(new_user.has_group("yorkjaya_project_qc.group_yorkjaya_supervisor"))

        # Admin Internal tidak otomatis dapat membaca nilai kontrak (A-05)
        with self.assertRaises(AccessError):
            self.project_a.with_user(self.user_admin).read(["contract_value"])

        # Admin Internal tidak dapat menggunakan wizard arahan Direktur
        with self.assertRaises(AccessError):
            self.env["yorkjaya.director.note.wizard"].with_user(self.user_admin).create(
                {"project_id": self.project_a.id, "note": "Bukan Direktur"}
            )

    # ==================================================================
    # F-04 / FR-04 / UC-04: Pencatatan Progres Harian & Foto Bukti Kerja
    # ==================================================================
    def test_07_supervisor_records_daily_progress_with_photos_and_syncs_task(self):
        """FR-04 Normal: Supervisor mengisi progres harian + foto, progres task & dashboard terbarui."""
        self.task_a.with_user(self.user_supervisor_a).action_start_work()

        report = self.ProgressReport.with_user(self.user_supervisor_a).create(
            {
                "name": "Hari 1 - Pemasangan Bracket & Pipa Utama",
                "task_id": self.task_a.id,
                "report_date": self.today,
                "progress_percent": 45.0,
                "activity_description": "Pemasangan bracket penyangga dan penarikan pipa tembaga 60 meter.",
                "field_issue": "Akses lift barang mall terbatas hingga pukul 11.00 WIB.",
                "technician_present_count": 4,
                "photo_ids": [
                    self._photo_vals("Kondisi awal area shaft", stage="before"),
                    self._photo_vals("Pemasangan pipa tembaga selesai", stage="during"),
                ],
            }
        )

        self.assertTrue(report.code.startswith("PRG/"))
        self.assertEqual(report.supervisor_id, self.user_supervisor_a)
        self.assertTrue(report.submitted_at)
        self.assertEqual(report.photo_count, 2)
        self.assertEqual(report.project_id, self.project_a)

        # Persentase & tanggal laporan terakhir pada task otomatis terbarui
        self.assertAlmostEqual(self.task_a.progress_percent, 45.0)
        self.assertEqual(self.task_a.last_progress_date, self.today)
        self.assertEqual(self.task_a.progress_report_count, 1)
        self.assertAlmostEqual(self.project_a.dashboard_progress, 45.0)

        # Chatter task mencatat riwayat laporan progres
        self.assertTrue(
            any(report.code in str(msg.body) for msg in self.task_a.message_ids)
        )

        # Integrasi F-05: cron pengingat harian tidak mengirim pengingat jika hari ini sudah melapor
        self.Task._cron_daily_progress_reminder()
        reminder_activities = self.task_a.activity_ids.filtered(
            lambda a: a.summary == "Pengingat: laporan progres harian belum diisi"
        )
        self.assertFalse(reminder_activities)

    def test_08_delay_sync_backdated_report_preserves_latest_progress(self):
        """FR-04 / OW-03: Laporan delay sync kemarin tetap tersimpan tanpa menimpa progres hari ini."""
        self.task_a.with_user(self.user_supervisor_a).action_start_work()

        # Laporan hari ini (60%)
        self.ProgressReport.with_user(self.user_supervisor_a).create(
            {
                "name": "Progres Hari Ini",
                "task_id": self.task_a.id,
                "report_date": self.today,
                "progress_percent": 60.0,
                "activity_description": "Penyambungan manifold selesai.",
                "technician_present_count": 3,
                "photo_ids": [self._photo_vals("Manifold terpasang", stage="during")],
            }
        )
        # Input susulan (delay sync) untuk kemarin (35%)
        delayed = self.ProgressReport.with_user(self.user_supervisor_a).create(
            {
                "name": "Progres Kemarin (Delay Sync Basement)",
                "task_id": self.task_a.id,
                "report_date": self.today - timedelta(days=1),
                "progress_percent": 35.0,
                "activity_description": "Persiapan lokasi dan pembongkaran insulasi lama.",
                "technician_present_count": 3,
                "is_delayed_sync": True,
                "delay_sync_note": "Tidak ada sinyal di basement mall, diunggah setelah keluar area.",
                "photo_ids": [self._photo_vals("Area basement sebelum insulasi", stage="before")],
            }
        )
        self.assertTrue(delayed.is_delayed_sync)
        # Progres task tetap mengacu ke laporan terbaru (hari ini = 60%)
        self.assertAlmostEqual(self.task_a.progress_percent, 60.0)
        self.assertEqual(self.task_a.last_progress_date, self.today)
        self.assertEqual(self.task_a.progress_report_count, 2)

    def test_09_progress_report_rejects_missing_photo_or_invalid_inputs(self):
        """FR-04 Negatif (II.1.4): Tolak jika tanpa foto, persentase kosong/invalid, task belum working, atau foto > 5MB."""
        # Task belum berstatus working -> ditolak
        with self.assertRaises(ValidationError):
            self.ProgressReport.with_user(self.user_supervisor_a).create(
                {
                    "name": "Laporan Saat Masih Assigned",
                    "task_id": self.task_a.id,
                    "progress_percent": 10.0,
                    "activity_description": "Belum mulai kerja.",
                    "photo_ids": [self._photo_vals()],
                }
            )

        self.task_a.with_user(self.user_supervisor_a).action_start_work()

        # Tanpa foto bukti kerja -> ditolak dengan pesan wajib foto (II.1.4 #1-3)
        with self.assertRaisesRegex(ValidationError, "Foto bukti kerja wajib diunggah minimal 1"):
            self.ProgressReport.with_user(self.user_supervisor_a).create(
                {
                    "name": "Laporan Tanpa Foto",
                    "task_id": self.task_a.id,
                    "progress_percent": 25.0,
                    "activity_description": "Pemasangan selesai sebagian.",
                    "technician_present_count": 2,
                }
            )

        # Persentase kosong / 0 / > 100 -> ditolak (II.1.4 #4)
        with self.assertRaises(ValidationError):
            self.ProgressReport.with_user(self.user_supervisor_a).create(
                {
                    "name": "Laporan Tanpa Persentase",
                    "task_id": self.task_a.id,
                    "activity_description": "Lupa isi persentase.",
                    "photo_ids": [self._photo_vals()],
                }
            )
        with self.assertRaises(ValidationError):
            self.ProgressReport.with_user(self.user_supervisor_a).create(
                {
                    "name": "Laporan Persentase 0",
                    "task_id": self.task_a.id,
                    "progress_percent": 0.0,
                    "activity_description": "Persentase nol.",
                    "photo_ids": [self._photo_vals()],
                }
            )
        with self.assertRaises(ValidationError):
            self.ProgressReport.with_user(self.user_supervisor_a).create(
                {
                    "name": "Laporan Persentase > 100",
                    "task_id": self.task_a.id,
                    "progress_percent": 120.0,
                    "activity_description": "Melebihi seratus persen.",
                    "photo_ids": [self._photo_vals()],
                }
            )

        # Jumlah teknisi negatif & tanggal masa depan -> ditolak
        with self.assertRaises(ValidationError):
            self.ProgressReport.with_user(self.user_supervisor_a).create(
                {
                    "name": "Teknisi Negatif",
                    "task_id": self.task_a.id,
                    "progress_percent": 20.0,
                    "activity_description": "Salah input jumlah teknisi.",
                    "technician_present_count": -1,
                    "photo_ids": [self._photo_vals()],
                }
            )
        with self.assertRaises(ValidationError):
            self.ProgressReport.with_user(self.user_supervisor_a).create(
                {
                    "name": "Tanggal Masa Depan",
                    "task_id": self.task_a.id,
                    "report_date": self.today + timedelta(days=2),
                    "progress_percent": 20.0,
                    "activity_description": "Tanggal salah.",
                    "photo_ids": [self._photo_vals()],
                }
            )

        # Ukuran foto > 5 MB -> ditolak (QR-4)
        oversized_b64 = base64.b64encode(b"x" * (5 * 1024 * 1024 + 10))
        with self.assertRaises(ValidationError):
            self.ProgressReport.with_user(self.user_supervisor_a).create(
                {
                    "name": "Foto Terlalu Besar",
                    "task_id": self.task_a.id,
                    "progress_percent": 20.0,
                    "activity_description": "Foto melebihi batas 5 MB.",
                    "photo_ids": [self._photo_vals(image=oversized_b64)],
                }
            )

    def test_10_supervisor_cannot_report_or_read_other_supervisors_progress(self):
        """FR-06 + FR-04: Supervisor A tidak boleh membuat atau membaca laporan progres pada task milik Supervisor B."""
        self.task_b.with_user(self.user_supervisor_b).action_start_work()

        # Supervisor A mencoba input progres pada task Supervisor B -> AccessError
        with self.assertRaises(AccessError):
            self.ProgressReport.with_user(self.user_supervisor_a).create(
                {
                    "name": "Progres Ilegal Lintas Supervisor",
                    "task_id": self.task_b.id,
                    "progress_percent": 25.0,
                    "activity_description": "Bukan task milik Supervisor A.",
                    "photo_ids": [self._photo_vals()],
                }
            )

        # Supervisor B membuat laporan valid; Supervisor A tidak boleh membacanya
        report_b = self.ProgressReport.with_user(self.user_supervisor_b).create(
            {
                "name": "Progres Valid Supervisor B",
                "task_id": self.task_b.id,
                "progress_percent": 50.0,
                "activity_description": "Bongkar kompresor selesai.",
                "photo_ids": [self._photo_vals("Kompresor dibongkar", stage="during")],
            }
        )
        with self.assertRaises(AccessError):
            report_b.with_user(self.user_supervisor_a).read(["name"])
        # Supervisor B sendiri tidak dapat menghapus laporan progresnya (audit trail)
        with self.assertRaises(AccessError):
            report_b.with_user(self.user_supervisor_b).unlink()

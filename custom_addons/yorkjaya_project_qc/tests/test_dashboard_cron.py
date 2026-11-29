from datetime import timedelta

from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase

OVERDUE_SUMMARY = "Task melewati tanggal target"
REMINDER_SUMMARY = "Pengingat: laporan progres harian belum diisi"


@tagged("post_install", "-at_install")
class TestDashboardCron(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Task = cls.env["yorkjaya.task"]
        cls.Project = cls.env["yorkjaya.project"]
        cls.today = cls.Task._ymb_today()

        users = cls.env["res.users"].with_context(no_reset_password=True)
        cls.manager = users.create(
            {
                "name": "Manager Uji",
                "login": "ymb_manager_uji",
                "email": "manager.uji@example.com",
                "groups_id": [(6, 0, [cls.env.ref("yorkjaya_project_qc.group_yorkjaya_manager").id])],
            }
        )
        cls.supervisor = users.create(
            {
                "name": "Supervisor Uji",
                "login": "ymb_supervisor_uji",
                "email": "supervisor.uji@example.com",
                "groups_id": [(6, 0, [cls.env.ref("yorkjaya_project_qc.group_yorkjaya_user").id])],
            }
        )
        cls.director = users.create(
            {
                "name": "Direktur Uji",
                "login": "ymb_direktur_uji",
                "email": "direktur.uji@example.com",
                "groups_id": [(6, 0, [cls.env.ref("yorkjaya_project_qc.group_yorkjaya_director").id])],
            }
        )
        cls.project = cls._create_project("PO-UJI-001")

    @classmethod
    def _create_project(cls, po_number, deadline_offset=10):
        return cls.Project.create(
            {
                "name": f"Proyek Uji {po_number}",
                "po_number": po_number,
                "client_name": "PT Pelanggan Fiktif",
                "work_type": "instalasi",
                "start_date": cls.today - timedelta(days=10),
                "deadline_date": cls.today + timedelta(days=deadline_offset),
                "manager_id": cls.manager.id,
            }
        )

    def _create_task(self, deadline_offset, project=None):
        return self.Task.create(
            {
                "name": "Paket Pekerjaan Uji",
                "project_id": (project or self.project).id,
                "supervisor_id": self.supervisor.id,
                "deadline_date": self.today + timedelta(days=deadline_offset),
            }
        )

    @staticmethod
    def _activities(record, summary, user):
        return record.activity_ids.filtered(lambda a: a.summary == summary and a.user_id == user)

    # ------------------------------------------------------------------
    # F-05: notifikasi keterlambatan
    # ------------------------------------------------------------------
    def test_overdue_task_is_flagged_and_notified_once(self):
        task = self._create_task(deadline_offset=-1)
        self.assertTrue(task.is_overdue)

        self.Task._cron_check_overdue_tasks()
        self.assertTrue(task.overdue_notified)
        self.assertEqual(len(self._activities(task, OVERDUE_SUMMARY, self.manager)), 1)
        self.assertTrue(any("Peringatan Keterlambatan" in str(m.body) for m in task.message_ids))

        self.Task._cron_check_overdue_tasks()
        self.assertEqual(len(self._activities(task, OVERDUE_SUMMARY, self.manager)), 1, "Tidak boleh duplikat")

    def test_task_before_deadline_is_not_flagged(self):
        task = self._create_task(deadline_offset=1)
        self.Task._cron_check_overdue_tasks()
        self.assertFalse(task.is_overdue)
        self.assertFalse(task.activity_ids)

    def test_task_with_approved_bapp_is_not_flagged(self):
        project = self._create_project("PO-UJI-002")
        task = self._create_task(deadline_offset=-3, project=project)
        project.write({"state": "invoiced"})
        self.Task._cron_check_overdue_tasks()
        self.assertFalse(task.is_overdue)
        self.assertFalse(self._activities(task, OVERDUE_SUMMARY, self.manager))

    def test_extended_deadline_resets_flags(self):
        task = self._create_task(deadline_offset=-1)
        self.Task._cron_check_overdue_tasks()
        task.write({"deadline_date": self.today + timedelta(days=5)})
        self.assertFalse(task.is_overdue)
        self.Task._cron_check_overdue_tasks()
        self.assertFalse(task.overdue_notified)

    # ------------------------------------------------------------------
    # F-05: pengingat progres harian
    # ------------------------------------------------------------------
    def test_progress_reminder_for_working_task_without_report(self):
        task = self._create_task(deadline_offset=5)
        task.action_start_work()
        self.Task._cron_daily_progress_reminder()
        self.assertEqual(len(self._activities(task, REMINDER_SUMMARY, self.supervisor)), 1)

        self.Task._cron_daily_progress_reminder()
        self.assertEqual(len(self._activities(task, REMINDER_SUMMARY, self.supervisor)), 1, "Tidak boleh duplikat")

    def test_no_reminder_when_reported_today_or_not_started(self):
        reported = self._create_task(deadline_offset=5)
        reported.action_start_work()
        reported.write({"progress_percent": 30.0})
        self.assertEqual(reported.last_progress_date, self.today)

        not_started = self._create_task(deadline_offset=5)

        self.Task._cron_daily_progress_reminder()
        self.assertFalse(self._activities(reported, REMINDER_SUMMARY, self.supervisor))
        self.assertFalse(self._activities(not_started, REMINDER_SUMMARY, self.supervisor))

    # ------------------------------------------------------------------
    # F-12: dashboard
    # ------------------------------------------------------------------
    def test_dashboard_summary_and_status_labels(self):
        self._create_task(deadline_offset=5).write({"progress_percent": 40.0})
        self._create_task(deadline_offset=5).write({"progress_percent": 80.0})
        self.assertEqual(self.project.dashboard_task_count, 2)
        self.assertAlmostEqual(self.project.dashboard_progress, 60.0)
        self.assertEqual(self.project.dashboard_status, "on_track")

        self.project.write({"state": "bapp_submitted"})
        self.assertEqual(self.project.bapp_status, "submitted")
        self.assertEqual(self.project.dashboard_status, "waiting_bapp")

        self.project.write({"state": "done"})
        self.assertEqual(self.project.dashboard_status, "done")
        self.assertEqual(self.project.invoice_paid_count, 1)

    def test_dashboard_marks_late_project(self):
        project = self._create_project("PO-UJI-003")
        self._create_task(deadline_offset=-2, project=project)
        self.Task._cron_check_overdue_tasks()
        self.assertTrue(project.is_late)
        self.assertEqual(project.dashboard_status, "late")
        self.assertEqual(project.overdue_task_count, 1)

    def test_dashboard_menu_hidden_for_supervisor(self):
        menu = self.env.ref("yorkjaya_project_qc.menu_yorkjaya_dashboard")
        Menu = self.env["ir.ui.menu"]
        self.assertNotIn(menu.id, Menu.with_user(self.supervisor)._visible_menu_ids())
        self.assertIn(menu.id, Menu.with_user(self.manager)._visible_menu_ids())

    # ------------------------------------------------------------------
    # F-12: arahan Direktur
    # ------------------------------------------------------------------
    def _director_wizard(self, note):
        return (
            self.env["yorkjaya.director.note.wizard"]
            .with_user(self.director)
            .with_context(active_model="yorkjaya.project", active_id=self.project.id)
            .create({"note": note})
        )

    def test_director_note_is_saved_and_sent_to_manager(self):
        wizard = self._director_wizard("Percepat pemasangan dan koordinasikan jadwal QC.")
        self.assertEqual(wizard.project_id, self.project)
        self.assertEqual(wizard.assigned_user_id, self.manager)

        wizard.action_confirm()
        self.assertIn("Percepat pemasangan", self.project.director_notes)
        self.assertTrue(self.project.has_director_note)
        self.assertEqual(len(self._activities(self.project, "Arahan Direktur", self.manager)), 1)
        self.assertTrue(any("Percepat pemasangan" in str(m.body) for m in self.project.message_ids))

    def test_empty_director_note_is_rejected(self):
        wizard = self._director_wizard("   ")
        with self.assertRaises(UserError):
            wizard.action_confirm()
        self.assertFalse(self.project.director_notes)
        self.assertFalse(self.project.activity_ids)

    def test_only_director_can_use_note_wizard(self):
        with self.assertRaises(AccessError):
            self.env["yorkjaya.director.note.wizard"].with_user(self.manager).create(
                {"project_id": self.project.id, "note": "Tidak berhak"}
            )

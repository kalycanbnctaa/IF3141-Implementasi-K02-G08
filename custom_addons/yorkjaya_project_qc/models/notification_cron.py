"""F-05 / FR-11 / UC-05: Notifikasi Keterlambatan Tahap dan Pengingat Progres.

Dijalankan oleh dua ``ir.cron`` (lihat ``data/ir_cron_data.xml``):

* ``_cron_check_overdue_tasks``: menandai task yang melewati tenggat dan
  mengirim activity ke Project Manager penanggung jawab.
* ``_cron_daily_progress_reminder``: mengingatkan Supervisor yang belum
  memperbarui progres harian untuk task berstatus "Sedang Dikerjakan".
"""

from markupsafe import Markup

from odoo import _, api, fields, models

# Status proyek yang berarti BAPP sudah disetujui pelanggan (task dianggap selesai).
FINISHED_PROJECT_STATES = ("invoiced", "done")
# Hanya task yang sedang dikerjakan yang diingatkan (task "Ditugaskan"/Persiapan tidak).
REMINDER_TASK_STATES = ("working",)
DEFAULT_TZ = "Asia/Jakarta"


class YorkjayaTaskNotification(models.Model):
    _name = "yorkjaya.task"
    _inherit = ["yorkjaya.task", "mail.activity.mixin"]

    is_overdue = fields.Boolean(
        string="Terlambat",
        compute="_compute_is_overdue",
        store=True,
        help="Tenggat tahap sudah lewat, tetapi BAPP proyek belum disetujui.",
    )
    overdue_notified = fields.Boolean(
        string="Notifikasi Keterlambatan Terkirim",
        copy=False,
        readonly=True,
        help="Mencegah notifikasi keterlambatan dikirim berulang untuk task yang sama.",
    )
    last_progress_date = fields.Date(
        string="Laporan Progres Terakhir",
        copy=False,
        readonly=True,
        help="Tanggal terakhir progres harian task diperbarui.",
    )

    # ------------------------------------------------------------------
    # Helper
    # ------------------------------------------------------------------
    def _ymb_today(self):
        """Tanggal hari ini menurut zona waktu pengguna (default WIB)."""
        tz = self.env.context.get("tz") or self.env.user.tz or DEFAULT_TZ
        return fields.Date.context_today(self.with_context(tz=tz))

    def _ymb_is_finished(self):
        """Task selesai bila BAPP proyeknya sudah disetujui."""
        self.ensure_one()
        return self.project_id.state in FINISHED_PROJECT_STATES

    @api.depends("deadline_date", "project_id.state")
    def _compute_is_overdue(self):
        today = self._ymb_today()
        for task in self:
            task.is_overdue = bool(task.deadline_date and task.deadline_date < today and not task._ymb_is_finished())

    def write(self, vals):
        if "progress_percent" in vals and "last_progress_date" not in vals:
            vals = dict(vals, last_progress_date=self._ymb_today())
        return super().write(vals)

    def _ymb_refresh_overdue(self):
        """Hitung ulang ``is_overdue`` karena nilainya bergantung pada tanggal hari ini."""
        tasks = self.search(
            ["|", ("is_overdue", "=", True), ("project_id.state", "not in", FINISHED_PROJECT_STATES)]
        )
        self.env.add_to_compute(self._fields["is_overdue"], tasks)
        tasks.flush_recordset(["is_overdue"])
        self.env["yorkjaya.project"]._ymb_refresh_dashboard()
        return tasks

    def _ymb_tasks_reported_today(self):
        """Subset task yang sudah memiliki laporan progres hari ini.

        Titik integrasi F-04 (Orang 2): saat model laporan progres harian sudah ada,
        cukup isi ``last_progress_date`` ketika laporan dibuat, atau override method ini.
        """
        today = self._ymb_today()
        return self.filtered(lambda t: t.last_progress_date == today)

    # ------------------------------------------------------------------
    # Cron
    # ------------------------------------------------------------------
    @api.model
    def _cron_check_overdue_tasks(self):
        """UC-05 langkah 1-3 & 6: tandai task terlambat lalu beri tahu Project Manager."""
        tasks = self._ymb_refresh_overdue()

        # Tenggat diperpanjang / BAPP disetujui: buka kembali penanda notifikasi.
        tasks.filtered(lambda t: not t.is_overdue and t.overdue_notified).write({"overdue_notified": False})

        to_notify = tasks.filtered(lambda t: t.is_overdue and not t.overdue_notified)
        today = self._ymb_today()
        for task in to_notify:
            manager = task.project_id.manager_id
            note = _(
                "Task %(task)s pada proyek %(project)s melewati tanggal target %(deadline)s "
                "dan BAPP belum disetujui.",
                task=task.display_name,
                project=task.project_id.display_name,
                deadline=fields.Date.to_string(task.deadline_date),
            )
            task.message_post(
                body=Markup("<p><b>%s</b></p><p>%s</p>") % (_("Peringatan Keterlambatan"), note),
                subtype_xmlid="mail.mt_note",
            )
            if manager:
                task.activity_schedule(
                    "mail.mail_activity_data_todo",
                    date_deadline=today,
                    summary=_("Task melewati tanggal target"),
                    note=note,
                    user_id=manager.id,
                )
        to_notify.write({"overdue_notified": True})
        return True

    @api.model
    def _cron_daily_progress_reminder(self):
        today = self._ymb_today()
        summary = _("Pengingat: laporan progres harian belum diisi")
        tasks = self.search(
            [
                ("state", "in", REMINDER_TASK_STATES),
                ("supervisor_id", "!=", False),
                ("project_id.state", "not in", FINISHED_PROJECT_STATES),
            ]
        )
        pending = tasks - tasks._ymb_tasks_reported_today()
        todo_type = self.env.ref("mail.mail_activity_data_todo")
        for task in pending:
            already_reminded = task.activity_ids.filtered(
                lambda a, t=task: a.activity_type_id == todo_type
                and a.user_id == t.supervisor_id
                and a.summary == summary
                and a.date_deadline == today
            )
            if already_reminded:
                continue
            task.activity_schedule(
                "mail.mail_activity_data_todo",
                date_deadline=today,
                summary=summary,
                note=_(
                    "Progres harian task %(task)s belum diperbarui hari ini. "
                    "Silakan isi laporan progres beserta foto bukti kerja.",
                    task=task.display_name,
                ),
                user_id=task.supervisor_id.id,
            )
        return True

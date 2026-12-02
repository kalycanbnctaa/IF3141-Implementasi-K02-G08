"""F-12 / FR-08 / UC-12: Dashboard Pemantauan Proyek dan Arahan Direktur.
Semua field ringkasan bersifat ``store=True`` agar dapat dipakai di view
Graph/Pivot dan halaman dashboard tetap cepat dibuka (QR-4).
Nominal kontrak/penagihan sengaja tidak ditampilkan (kerahasiaan & skenario uji II.1.8).
"""

from odoo import api, fields, models

from .notification_cron import FINISHED_PROJECT_STATES


class YorkjayaProjectDashboard(models.Model):
    _name = "yorkjaya.project"
    _inherit = ["yorkjaya.project", "mail.activity.mixin"]

    dashboard_task_count = fields.Integer(string="Jumlah Task", compute="_compute_task_summary", store=True)
    dashboard_progress = fields.Float(
        string="Progres Proyek (%)",
        compute="_compute_task_summary",
        store=True,
        group_operator="avg",
    )
    overdue_task_count = fields.Integer(string="Task Terlambat", compute="_compute_task_summary", store=True)
    qc_pending_count = fields.Integer(string="Menunggu QC", compute="_compute_task_summary", store=True)
    qc_passed_count = fields.Integer(string="Lulus QC", compute="_compute_task_summary", store=True)

    bapp_status = fields.Selection(
        [
            ("none", "Belum Diajukan"),
            ("submitted", "Diajukan ke Pelanggan"),
            ("rejected", "Ditolak"),
            ("approved", "Disetujui"),
        ],
        string="Status BAPP",
        compute="_compute_billing_summary",
        store=True,
    )
    invoice_draft_count = fields.Integer(string="Invoice Draf", compute="_compute_billing_summary", store=True)
    invoice_posted_count = fields.Integer(string="Invoice Terbit", compute="_compute_billing_summary", store=True)
    invoice_paid_count = fields.Integer(string="Invoice Lunas", compute="_compute_billing_summary", store=True)

    is_late = fields.Boolean(string="Terlambat", compute="_compute_dashboard_status", store=True)
    dashboard_status = fields.Selection(
        [
            ("on_track", "Sesuai Jadwal"),
            ("waiting_bapp", "Menunggu BAPP"),
            ("needs_fix", "Perlu Perbaikan"),
            ("late", "Terlambat"),
            ("done", "Selesai"),
        ],
        string="Status Pemantauan",
        compute="_compute_dashboard_status",
        store=True,
    )
    director_notes = fields.Text(string="Arahan Direktur", readonly=True, copy=False)
    has_director_note = fields.Boolean(
        string="Ada Arahan Direktur", compute="_compute_has_director_note", store=True
    )

    @api.depends("task_ids.progress_percent", "task_ids.state", "task_ids.is_overdue")
    def _compute_task_summary(self):
        for project in self:
            tasks = project.task_ids
            project.dashboard_task_count = len(tasks)
            project.dashboard_progress = sum(tasks.mapped("progress_percent")) / len(tasks) if tasks else 0.0
            project.overdue_task_count = len(tasks.filtered("is_overdue"))
            project.qc_pending_count = len(tasks.filtered(lambda t: t.state == "qc_ready"))
            project.qc_passed_count = len(
                tasks.filtered(lambda t: t.state in ("approved", "bapp_submitted", "bapp_approved"))
            )

    @api.depends(
        "state",
        "task_ids.bapp_status",
        "bapp_ids.acceptance_status",
        "bapp_ids.revision_count",
        "invoice_ids.state",
    )
    def _compute_billing_summary(self):
        for project in self:
            project.bapp_status = project._ymb_get_bapp_status()
            counts = project._ymb_get_invoice_counts()
            project.invoice_draft_count = counts["draft"]
            project.invoice_posted_count = counts["posted"]
            project.invoice_paid_count = counts["paid"]

    @api.depends(
        "deadline_date",
        "state",
        "overdue_task_count",
        "bapp_status",
        "bapp_revision_ids.fix_status",
    )
    def _compute_dashboard_status(self):
        today = self.env["yorkjaya.task"]._ymb_today()
        for project in self:
            finished = project.state in FINISHED_PROJECT_STATES
            project.is_late = not finished and bool(
                (project.deadline_date and project.deadline_date < today) or project.overdue_task_count
            )
            if finished:
                status = "done"
            elif project.is_late:
                status = "late"
            elif project._ymb_needs_fix():
                status = "needs_fix"
            elif project.bapp_status == "submitted":
                status = "waiting_bapp"
            else:
                status = "on_track"
            project.dashboard_status = status

    @api.depends("director_notes")
    def _compute_has_director_note(self):
        for project in self:
            project.has_director_note = bool(project.director_notes)

    def _ymb_get_bapp_status(self):
        self.ensure_one()
        tasks = self.task_ids
        if tasks and "bapp_status" in tasks._fields:
            task_statuses = set(tasks.mapped("bapp_status")) - {"none", "draft"}
            if "rejected" in task_statuses:
                return "rejected"
            if "submitted" in task_statuses:
                return "submitted"
            if task_statuses == {"approved"}:
                return "approved"

        bapps = self.bapp_ids.filtered(lambda b: b.acceptance_status != "draft")
        if bapps:
            statuses = set(bapps.mapped("acceptance_status"))
            if "rejected" in statuses:
                return "rejected"
            if "submitted" in statuses:
                return "submitted"
            if statuses == {"approved"}:
                return "approved"
        if self.state == "bapp_submitted":
            return "submitted"
        if self.state in FINISHED_PROJECT_STATES:
            return "approved"
        return "none"

    def _ymb_get_invoice_counts(self):
        """Hanya menghitung jumlah invoice per status (tanpa nominal).

        ``sudo()`` dipasang sebelum mengakses ``invoice_ids`` agar peran yang tidak
        punya ACL invoice (Supervisor, Direktur) tetap bisa memicu hitung ulang
        dashboard tanpa membaca data invoice dengan hak miliknya.
        """
        self.ensure_one()
        invoices = self.sudo().invoice_ids
        return {
            "draft": len(invoices.filtered(lambda inv: inv.state == "draft")),
            "posted": len(invoices.filtered(lambda inv: inv.state == "posted")),
            "paid": len(invoices.filtered(lambda inv: inv.state == "paid")),
        }

    def _ymb_needs_fix(self):
        self.ensure_one()
        has_open_revision = any(rev.fix_status != "verified" for rev in self.bapp_revision_ids)
        return self.bapp_status == "rejected" or has_open_revision

    @api.model
    def _ymb_refresh_dashboard(self):
        """Hitung ulang status yang bergantung pada tanggal hari ini (dipanggil cron)."""
        projects = self.search(["|", ("is_late", "=", True), ("state", "not in", FINISHED_PROJECT_STATES)])
        for fname in ("is_late", "dashboard_status"):
            self.env.add_to_compute(self._fields[fname], projects)
        projects.flush_recordset(["is_late", "dashboard_status"])
        return projects
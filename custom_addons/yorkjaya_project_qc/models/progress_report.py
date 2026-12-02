"""F-03 & F-04 (FR-06 & FR-04 / UC-03 & UC-04): Hak Akses Berbasis Peran & Laporan Progres Harian.

Modul ini berisi:
- Penguatan hak akses tingkat field dan operasi pada ``yorkjaya.project`` dan
  ``yorkjaya.task`` (isolasi nilai kontrak, batasan tulis Direktur, dan
  batasan ubah penugasan oleh Supervisor).
- Model ``yorkjaya.progress.report`` (D-06) dan ``yorkjaya.progress.photo`` (D-07)
  untuk pencatatan progres harian lapangan beserta validasi foto bukti kerja,
  dukungan *delay sync* (OW-03 / AR-02), sinkronisasi otomatis persentase
  progres *task*, dan integrasi pengingat cron (F-05).
"""

import base64
import binascii

from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

MAX_PHOTO_SIZE_BYTES = 5 * 1024 * 1024  # 5 MB (QR-4 & Skenario Uji II.1.4)
DIRECTOR_ALLOWED_PROJECT_FIELDS = {
    "director_notes",
    "message_follower_ids",
    "message_ids",
    "activity_ids",
    "message_main_attachment_id",
}
SUPERVISOR_RESTRICTED_TASK_FIELDS = {
    "name",
    "project_id",
    "supervisor_id",
    "technician_ids",
    "deadline_date",
}


class YorkjayaProjectSecurity(models.Model):
    _name = "yorkjaya.project"
    _inherit = ["yorkjaya.project"]

    contract_value = fields.Float(
        groups="yorkjaya_project_qc.group_yorkjaya_manager,yorkjaya_project_qc.group_yorkjaya_finance",
    )

    def _check_manager_or_admin(self):
        if self.env.su:
            return
        user = self.env.user
        if not (
            user.has_group("yorkjaya_project_qc.group_yorkjaya_manager")
            or user.has_group("yorkjaya_project_qc.group_yorkjaya_admin")
            or user.has_group("base.group_system")
        ):
            raise AccessError(
                _("Hanya Project/Service Manager atau Administrator yang berwenang mengubah status proyek.")
            )

    def write(self, vals):
        if not self.env.su:
            user = self.env.user
            is_director_only = (
                user.has_group("yorkjaya_project_qc.group_yorkjaya_director")
                and not user.has_group("yorkjaya_project_qc.group_yorkjaya_manager")
                and not user.has_group("yorkjaya_project_qc.group_yorkjaya_admin")
            )
            if is_director_only:
                disallowed = set(vals.keys()) - DIRECTOR_ALLOWED_PROJECT_FIELDS
                if disallowed:
                    raise AccessError(
                        _(
                            "Direktur hanya diperbolehkan menambahkan arahan pada proyek, "
                            "bukan mengubah data operasional proyek."
                        )
                    )
        return super().write(vals)

    def action_start_project(self):
        self._check_manager_or_admin()
        return super().action_start_project()

    def action_submit_qc(self):
        self._check_manager_or_admin()
        return super().action_submit_qc()


class YorkjayaTaskProgress(models.Model):
    _name = "yorkjaya.task"
    _inherit = ["yorkjaya.task"]

    progress_report_ids = fields.One2many(
        comodel_name="yorkjaya.progress.report",
        inverse_name="task_id",
        string="Riwayat Laporan Progres Harian",
    )
    progress_photo_ids = fields.One2many(
        comodel_name="yorkjaya.progress.photo",
        inverse_name="task_id",
        string="Galeri Foto Bukti Kerja",
    )
    progress_report_count = fields.Integer(
        string="Jumlah Laporan Progres",
        compute="_compute_progress_report_count",
    )

    @api.depends("progress_report_ids")
    def _compute_progress_report_count(self):
        for task in self:
            task.progress_report_count = len(task.progress_report_ids)

    def write(self, vals):
        if not self.env.su:
            user = self.env.user
            is_supervisor_only = (
                user.has_group("yorkjaya_project_qc.group_yorkjaya_supervisor")
                and not user.has_group("yorkjaya_project_qc.group_yorkjaya_manager")
                and not user.has_group("yorkjaya_project_qc.group_yorkjaya_admin")
            )
            if is_supervisor_only and (set(vals.keys()) & SUPERVISOR_RESTRICTED_TASK_FIELDS):
                raise AccessError(
                    _(
                        "Supervisor tidak diperbolehkan mengubah detail penugasan "
                        "(nama task, proyek, supervisor, tim teknisi, atau tenggat)."
                    )
                )
        return super().write(vals)

    def _ymb_tasks_reported_today(self):
        """Integrasi F-04 -> F-05: task yang memiliki laporan progres hari ini tidak diingatkan."""
        today = self._ymb_today()
        reported = super()._ymb_tasks_reported_today()
        reported_by_log = self.filtered(
            lambda task: any(report.report_date == today for report in task.progress_report_ids)
        )
        return reported | reported_by_log

    def action_open_progress_reports(self):
        self.ensure_one()
        return {
            "name": _("Laporan Progres Harian - %(task)s", task=self.name),
            "type": "ir.actions.act_window",
            "res_model": "yorkjaya.progress.report",
            "view_mode": "tree,form",
            "domain": [("task_id", "=", self.id)],
            "context": {"default_task_id": self.id},
        }

    def action_create_progress_report(self):
        self.ensure_one()
        return {
            "name": _("Input Laporan Progres Harian"),
            "type": "ir.actions.act_window",
            "res_model": "yorkjaya.progress.report",
            "view_mode": "form",
            "target": "current",
            "context": {"default_task_id": self.id},
        }


class YorkjayaProgressReport(models.Model):
    _name = "yorkjaya.progress.report"
    _description = "Laporan Progres Harian Lapangan"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "report_date desc, submitted_at desc, id desc"

    code = fields.Char(
        string="Kode Laporan",
        required=True,
        copy=False,
        readonly=True,
        default=lambda self: _("New"),
    )
    name = fields.Char(string="Judul Laporan", required=True, tracking=True)
    task_id = fields.Many2one(
        comodel_name="yorkjaya.task",
        string="Paket Pekerjaan (Task)",
        required=True,
        ondelete="cascade",
        tracking=True,
    )
    project_id = fields.Many2one(
        comodel_name="yorkjaya.project",
        string="Proyek / PO",
        related="task_id.project_id",
        store=True,
        readonly=True,
    )
    supervisor_id = fields.Many2one(
        comodel_name="res.users",
        string="Supervisor Pengisi",
        default=lambda self: self.env.user,
        required=True,
        readonly=True,
        tracking=True,
    )
    report_date = fields.Date(
        string="Tanggal Laporan",
        required=True,
        default=lambda self: self.env["yorkjaya.task"]._ymb_today(),
        tracking=True,
    )
    submitted_at = fields.Datetime(
        string="Waktu Input",
        required=True,
        default=fields.Datetime.now,
        readonly=True,
    )
    progress_percent = fields.Float(
        string="Persentase Progres (%)",
        required=True,
        default=False,
        tracking=True,
    )
    activity_description = fields.Text(
        string="Uraian Aktivitas Pekerjaan",
        required=True,
    )
    field_issue = fields.Text(string="Kendala di Lapangan")
    technician_present_count = fields.Integer(
        string="Jumlah Teknisi Hadir",
        required=True,
        default=1,
        tracking=True,
    )
    is_delayed_sync = fields.Boolean(
        string="Input Tertunda (Delay Sync)",
        default=False,
        help="Tandai apabila data dicatat sementara di luar sistem karena keterbatasan sinyal di lokasi proyek (OW-03).",
    )
    delay_sync_note = fields.Char(
        string="Keterangan Delay Sync",
        help="Catatan waktu pencatatan awal di lapangan saat koneksi internet tidak tersedia.",
    )
    photo_ids = fields.One2many(
        comodel_name="yorkjaya.progress.photo",
        inverse_name="report_id",
        string="Foto Bukti Kerja",
    )
    photo_count = fields.Integer(
        string="Jumlah Foto",
        compute="_compute_photo_count",
        store=True,
    )

    @api.depends("photo_ids")
    def _compute_photo_count(self):
        for rec in self:
            rec.photo_count = len(rec.photo_ids)

    def _is_manager_or_admin(self):
        user = self.env.user
        return (
            self.env.su
            or user.has_group("yorkjaya_project_qc.group_yorkjaya_manager")
            or user.has_group("yorkjaya_project_qc.group_yorkjaya_admin")
            or user.has_group("base.group_system")
        )

    def _check_task_report_permission(self, tasks):
        """Memastikan Supervisor hanya mengelola laporan untuk task yang ditugaskan kepadanya."""
        if self._is_manager_or_admin():
            return
        for task in tasks.filtered(lambda t: t.exists()):
            if task.supervisor_id != self.env.user:
                raise AccessError(
                    _(
                        "Akses ditolak: Anda hanya dapat mengelola laporan progres "
                        "untuk task yang ditugaskan kepada Anda ('%(task)s').",
                        task=task.name,
                    )
                )

    @api.constrains("progress_percent")
    def _check_progress_percent(self):
        for rec in self:
            if rec.progress_percent is False or rec.progress_percent <= 0.0 or rec.progress_percent > 100.0:
                raise ValidationError(
                    _("Persentase progres wajib diisi dengan nilai lebih dari 0% sampai 100%.")
                )

    @api.constrains("technician_present_count")
    def _check_technician_present_count(self):
        for rec in self:
            if rec.technician_present_count < 0:
                raise ValidationError(_("Jumlah teknisi yang hadir tidak boleh bernilai negatif."))

    @api.constrains("report_date")
    def _check_report_date(self):
        today = self.env["yorkjaya.task"]._ymb_today()
        for rec in self:
            if rec.report_date and rec.report_date > today:
                raise ValidationError(_("Tanggal laporan progres tidak boleh di masa mendatang."))

    @api.constrains("photo_ids")
    def _check_photo_ids(self):
        for rec in self:
            if not rec.photo_ids:
                raise ValidationError(
                    _("Foto bukti kerja wajib diunggah minimal 1 sebelum laporan disimpan.")
                )

    def _sync_task_progress(self, tasks):
        """Perbarui persentase progres dan tanggal laporan terakhir pada task terkait."""
        for task in tasks.filtered(lambda t: t.exists()):
            latest = self.search(
                [("task_id", "=", task.id)],
                order="report_date desc, submitted_at desc, id desc",
                limit=1,
            )
            if latest:
                task.write(
                    {
                        "progress_percent": latest.progress_percent,
                        "last_progress_date": latest.report_date,
                    }
                )
            else:
                task.write({"progress_percent": 0.0, "last_progress_date": False})

    @api.model_create_multi
    def create(self, vals_list):
        prepared = []
        for raw_vals in vals_list:
            vals = dict(raw_vals)
            if vals.get("progress_percent") in (False, None):
                raise ValidationError(
                    _("Persentase progres wajib diisi dengan nilai lebih dari 0% sampai 100%.")
                )
            task_id = vals.get("task_id")
            if task_id:
                task = self.env["yorkjaya.task"].browse(task_id)
                if task.exists():
                    self._check_task_report_permission(task)
                    if task.state != "working":
                        raise ValidationError(
                            _(
                                "Laporan progres harian hanya dapat dicatat pada task berstatus "
                                "'Sedang Dikerjakan' (status saat ini: %(state)s).",
                                state=task.state,
                            )
                        )
            if vals.get("code", _("New")) == _("New"):
                vals["code"] = (
                    self.env["ir.sequence"].next_by_code("yorkjaya.progress.report")
                    or _("New")
                )
            if not self.env.su:
                vals["supervisor_id"] = self.env.user.id
                vals["submitted_at"] = fields.Datetime.now()
            else:
                vals.setdefault("supervisor_id", self.env.user.id)
                vals.setdefault("submitted_at", fields.Datetime.now())
            prepared.append(vals)

        records = super().create(prepared)
        records._check_photo_ids()
        self._sync_task_progress(records.mapped("task_id"))
        for rec in records:
            body = Markup("<p><b>%s</b> (%s) — %s%% | %s: %s | %s: %s</p>") % (
                rec.name,
                rec.code,
                f"{rec.progress_percent:.1f}",
                _("Teknisi hadir"),
                rec.technician_present_count,
                _("Pengisi"),
                rec.supervisor_id.name,
            )
            rec.task_id.message_post(body=body, subtype_xmlid="mail.mt_note")
        return records

    def write(self, vals):
        if not self.env.su:
            if {"supervisor_id", "submitted_at"} & set(vals.keys()):
                raise AccessError(
                    _("Identitas supervisor pengisi dan waktu input laporan tidak dapat diubah.")
                )
            self._check_task_report_permission(self.mapped("task_id"))
            if "task_id" in vals and vals["task_id"]:
                new_task = self.env["yorkjaya.task"].browse(vals["task_id"])
                self._check_task_report_permission(new_task)
                if new_task.exists() and new_task.state != "working":
                    raise ValidationError(
                        _(
                            "Laporan progres harian hanya dapat dipindahkan ke task berstatus "
                            "'Sedang Dikerjakan' (status saat ini: %(state)s).",
                            state=new_task.state,
                        )
                    )
        old_tasks = self.mapped("task_id")
        res = super().write(vals)
        if {"progress_percent", "report_date", "task_id"} & set(vals.keys()):
            self._sync_task_progress(old_tasks | self.mapped("task_id"))
        return res

    def unlink(self):
        self._check_task_report_permission(self.mapped("task_id"))
        tasks = self.mapped("task_id")
        res = super().unlink()
        self._sync_task_progress(tasks)
        return res


class YorkjayaProgressPhoto(models.Model):
    _name = "yorkjaya.progress.photo"
    _description = "Foto Bukti Kerja Lapangan"
    _order = "uploaded_at desc, id desc"

    report_id = fields.Many2one(
        comodel_name="yorkjaya.progress.report",
        string="Laporan Progres",
        required=True,
        ondelete="cascade",
    )
    task_id = fields.Many2one(
        comodel_name="yorkjaya.task",
        string="Paket Pekerjaan",
        related="report_id.task_id",
        store=True,
        readonly=True,
    )
    project_id = fields.Many2one(
        comodel_name="yorkjaya.project",
        string="Proyek / PO",
        related="report_id.project_id",
        store=True,
        readonly=True,
    )
    photo_stage = fields.Selection(
        selection=[
            ("before", "Sebelum Pengerjaan"),
            ("during", "Selama Pengerjaan"),
            ("after", "Setelah Pengerjaan"),
        ],
        string="Kategori Tahap",
        required=True,
        default="during",
    )
    image = fields.Binary(
        string="Foto Bukti Kerja",
        required=True,
        attachment=True,
    )
    image_filename = fields.Char(string="Nama Berkas Foto")
    caption = fields.Char(string="Keterangan Foto", required=True)
    uploaded_at = fields.Datetime(
        string="Waktu Unggah",
        default=fields.Datetime.now,
        readonly=True,
    )

    @api.model_create_multi
    def create(self, vals_list):
        report_model = self.env["yorkjaya.progress.report"]
        prepared = []
        for raw_vals in vals_list:
            vals = dict(raw_vals)
            if vals.get("report_id"):
                report = report_model.browse(vals["report_id"])
                if report.exists():
                    report_model._check_task_report_permission(report.task_id)
            if not self.env.su:
                vals["uploaded_at"] = fields.Datetime.now()
            prepared.append(vals)
        return super().create(prepared)

    def write(self, vals):
        if not self.env.su:
            if "uploaded_at" in vals:
                raise AccessError(_("Waktu unggah foto bukti kerja tidak dapat diubah."))
            report_model = self.env["yorkjaya.progress.report"]
            report_model._check_task_report_permission(self.mapped("report_id.task_id"))
        return super().write(vals)

    def unlink(self):
        report_model = self.env["yorkjaya.progress.report"]
        report_model._check_task_report_permission(self.mapped("report_id.task_id"))
        return super().unlink()

    @api.constrains("image")
    def _check_image_size(self):
        for rec in self:
            if not rec.image:
                continue
            data = rec.image.decode("ascii") if isinstance(rec.image, bytes) else rec.image
            cleaned = "".join(data.split())
            try:
                raw = base64.b64decode(cleaned, validate=True)
            except (binascii.Error, ValueError) as exc:
                raise ValidationError(_("Format berkas foto bukti kerja tidak valid.")) from exc
            if len(raw) > MAX_PHOTO_SIZE_BYTES:
                raise ValidationError(_("Ukuran foto bukti kerja tidak boleh melebihi 5 MB."))
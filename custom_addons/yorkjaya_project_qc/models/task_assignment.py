from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError


class YorkjayaTask(models.Model):
    _name = "yorkjaya.task"
    _description = "Tugas Proyek Yorkjaya"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "deadline_date asc, id desc"

    code = fields.Char(
        string="Kode Tugas",
        required=True,
        copy=False,
        readonly=True,
        default=lambda self: _("New"),
        tracking=True,
    )
    name = fields.Char(string="Nama Tugas", required=True, tracking=True)
    project_id = fields.Many2one(
        "yorkjaya.project",
        string="Proyek",
        required=True,
        ondelete="cascade",
        tracking=True,
    )
    client_name = fields.Char(
        related="project_id.client_name",
        string="Klien",
        store=True,
        readonly=True,
    )
    supervisor_id = fields.Many2one(
        "res.users",
        string="Supervisor Lapangan",
        required=True,
        ondelete="restrict",
        tracking=True,
    )
    technician_ids = fields.Many2many(
        "hr.employee",
        string="Tim Teknisi",
    )
    deadline_date = fields.Date(string="Target Selesai", required=True, tracking=True)
    description = fields.Text(string="Deskripsi Tugas / Ruang Lingkup")
    progress_percent = fields.Float(string="Progres (%)", default=0.0)
    state = fields.Selection(
        [
            ("assigned", "Ditugaskan"),
            ("working", "Sedang Dikerjakan"),
            ("qc_ready", "Siap QC"),
            ("approved", "Lolos QC"),
        ],
        string="Status",
        default="assigned",
        required=True,
        tracking=True,
    )

    @api.constrains("progress_percent")
    def _check_progress_percent(self):
        for rec in self:
            if rec.progress_percent < 0.0 or rec.progress_percent > 100.0:
                raise ValidationError(_("Progres harus berada di antara 0% sampai 100%."))

    @api.constrains("deadline_date", "project_id")
    def _check_deadline_date(self):
        for rec in self:
            if (
                rec.deadline_date
                and rec.project_id.start_date
                and rec.deadline_date < rec.project_id.start_date
            ):
                raise ValidationError(
                    _("Target selesai tugas tidak boleh lebih awal dari tanggal mulai proyek.")
                )

    def _check_task_operator_permission(self):
        """Memastikan hanya Supervisor terkait atau Project Manager/Admin yang dapat memproses task."""
        if (
            self.env.su
            or self.env.user.has_group("yorkjaya_project_qc.group_yorkjaya_manager")
            or self.env.user.has_group("base.group_system")
        ):
            return
        for rec in self:
            if rec.supervisor_id != self.env.user:
                raise AccessError(
                    _(
                        "Akses ditolak: Anda hanya dapat memproses tugas yang ditugaskan kepada Anda ('%(task)s').",
                        task=rec.name,
                    )
                )

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("code", _("New")) in ("New", _("New")):
                vals["code"] = (
                    self.env["ir.sequence"].next_by_code("yorkjaya.task") or _("New")
                )
        tasks = super().create(vals_list)
        for task in tasks:
            task._notify_supervisor()
        return tasks

    def write(self, vals):
        if "state" in vals and not self.env.su:
            raise UserError(
                _(
                    "Status tugas tidak dapat diubah secara langsung. "
                    "Gunakan tombol alur kerja resmi pada formulir tugas."
                )
            )
        old_supervisors = {}
        if "supervisor_id" in vals:
            old_supervisors = {task.id: task.supervisor_id for task in self}
        res = super().write(vals)
        if "supervisor_id" in vals:
            for task in self:
                if old_supervisors.get(task.id) != task.supervisor_id:
                    task._notify_supervisor()
        if "technician_ids" in vals:
            for task in self:
                task.message_post(
                    body=Markup("<p>%s</p>")
                    % _(
                        "Tim teknisi diperbarui: %(names)s.",
                        names=", ".join(task.technician_ids.mapped("name")) or "-",
                    ),
                    subtype_xmlid="mail.mt_note",
                )
        return res

    def _notify_supervisor(self):
        self.ensure_one()
        supervisor = self.supervisor_id
        if not supervisor.partner_id or supervisor == self.env.user:
            return
        self.message_post(
            body=Markup("<p>%s</p>")
            % _(
                "Task %(task)s pada proyek %(project)s ditugaskan kepada %(user)s dengan tenggat %(deadline)s.",
                task=self.name,
                project=self.project_id.name,
                user=supervisor.name,
                deadline=fields.Date.to_string(self.deadline_date),
            ),
            partner_ids=[supervisor.partner_id.id],
            subtype_xmlid="mail.mt_comment",
        )

    def _sync_related_projects(self):
        self.mapped("project_id").sudo()._ymb_sync_operational_state()

    def action_start_work(self):
        self._check_task_operator_permission()
        for rec in self:
            if rec.state != "assigned":
                raise UserError(_("Hanya task berstatus Ditugaskan yang dapat dimulai."))
        self.sudo().write({"state": "working"})
        self._sync_related_projects()

    def action_ready_qc(self):
        self._check_task_operator_permission()
        for rec in self:
            if rec.state != "working":
                raise UserError(
                    _("Hanya task berstatus Sedang Dikerjakan yang dapat diajukan ke inspeksi QC.")
                )
        self.sudo().write({"state": "qc_ready"})
        self._sync_related_projects()
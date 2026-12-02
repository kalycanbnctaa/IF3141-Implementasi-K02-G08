"""F-07 / FR-02 / UC-07: Pengisian dan Verifikasi Hasil Checklist QC.

Satu record ``yorkjaya.qc.result`` = satu butir pemeriksaan pada satu task.
Nama field (``item_name``, ``acceptance_criteria``, ``is_mandatory``,
``result_status``, ``is_verified``, ``source_type``, ``inspection_notes``,
``qc_photo_file``) dipakai langsung oleh Stage Gate & BAPP (``bapp.py``)
dan revisi BAPP (``bapp_revision.py``), jadi jangan diganti namanya.
"""
from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

QC_FILL_STATES = ("qc_ready",)
QC_APPLY_STATES = ("assigned", "working", "qc_ready")
QC_FROZEN_STATES = ("approved", "bapp_submitted", "bapp_approved")
QC_LOCKED_FIELDS = {
    "item_name",
    "acceptance_criteria",
    "is_mandatory",
    "source_type",
    "template_line_id",
    "task_id",
}
QC_TEMPLATE_EDITOR_GROUP = "yorkjaya_project_qc.group_yorkjaya_manager"


class YorkjayaQcResult(models.Model):
    _name = "yorkjaya.qc.result"
    _description = "Hasil Pemeriksaan Checklist QC per Butir"
    _order = "task_id, sequence, id"

    task_id = fields.Many2one(
        "yorkjaya.task",
        string="Task Pekerjaan",
        required=True,
        ondelete="cascade",
        index=True,
    )
    task_state = fields.Selection(related="task_id.state", string="Status Task")
    project_id = fields.Many2one(related="task_id.project_id", store=True, string="Proyek")
    supervisor_id = fields.Many2one(related="task_id.supervisor_id", store=True, string="Supervisor")
    template_line_id = fields.Many2one(
        "yorkjaya.qc.template.line",
        string="Butir Template",
        ondelete="set null",
        readonly=True,
    )
    sequence = fields.Integer(string="No.", default=10)
    item_name = fields.Char(string="Butir Pemeriksaan", required=True)
    acceptance_criteria = fields.Text(string="Kriteria Lulus")
    source_type = fields.Selection(
        [
            ("internal", "Standar Internal"),
            ("po_special", "Kriteria Khusus PO"),
        ],
        string="Sumber Standar",
        default="internal",
        required=True,
    )
    is_mandatory = fields.Boolean(string="Wajib", default=True)
    result_status = fields.Selection(
        [
            ("pending", "Belum Diperiksa"),
            ("pass", "Lulus"),
            ("fail", "Gagal"),
        ],
        string="Hasil",
        default="pending",
        required=True,
    )
    inspection_notes = fields.Text(string="Catatan Pemeriksaan")
    qc_photo_file = fields.Binary(string="Foto Bukti QC", attachment=True)
    qc_photo_filename = fields.Char(string="Nama File Foto")
    is_verified = fields.Boolean(string="Terverifikasi", default=False)
    verified_by_id = fields.Many2one("res.users", string="Diverifikasi Oleh", readonly=True, copy=False)
    verified_at = fields.Datetime(string="Waktu Verifikasi", readonly=True, copy=False)

    @api.constrains("is_verified", "result_status")
    def _check_verified_has_result(self):
        for rec in self:
            if rec.is_verified and rec.result_status == "pending":
                raise ValidationError(
                    _(
                        "Butir '%(item)s' belum diperiksa. Isi hasil Lulus/Gagal sebelum menandai Terverifikasi.",
                        item=rec.item_name,
                    )
                )

    @staticmethod
    def _is_filling(vals):
        """True jika vals mengisi hasil QC (bukan sekadar reset verifikasi)."""
        return vals.get("result_status") in ("pass", "fail") or bool(vals.get("is_verified"))

    def _is_template_editor(self):
        """True jika user adalah superuser, Project/Service Manager, atau System Admin."""
        return (
            self.env.su
            or self.env.user.has_group(QC_TEMPLATE_EDITOR_GROUP)
            or self.env.user.has_group("base.group_system")
        )

    def _check_qc_operator_permission(self, tasks):
        """Memastikan Supervisor hanya mengelola checklist QC pada task yang ditugaskan kepadanya."""
        if self._is_template_editor():
            return
        for task in tasks.filtered(lambda t: t.exists()):
            if task.supervisor_id != self.env.user:
                raise AccessError(
                    _(
                        "Akses ditolak: Anda hanya dapat mengelola hasil QC untuk task "
                        "yang ditugaskan kepada Anda ('%(task)s').",
                        task=task.display_name,
                    )
                )

    def _check_not_frozen(self):
        """Mencegah perubahan atau penghapusan hasil QC setelah task lulus QC / diajukan BAPP."""
        if self.env.su:
            return
        for rec in self:
            if rec.task_id.state in QC_FROZEN_STATES:
                raise UserError(
                    _(
                        "Hasil QC pada task '%(task)s' sudah terkunci karena task telah Lulus QC / diajukan BAPP.",
                        task=rec.task_id.display_name,
                    )
                )

    def _check_task_fillable(self):
        for rec in self:
            if rec.task_id.state not in QC_FILL_STATES:
                raise UserError(
                    _(
                        "Checklist QC task '%(task)s' hanya dapat diisi saat task berstatus Siap QC. "
                        "Tekan 'Siap Inspeksi QC' terlebih dahulu.",
                        task=rec.task_id.display_name,
                    )
                )

    def _check_template_items_locked(self, vals):
        """Butir dari template & status wajib hanya boleh diubah oleh Manager (atau superuser)."""
        if self._is_template_editor():
            return
        if (QC_LOCKED_FIELDS & set(vals)) and self.filtered("template_line_id"):
            raise AccessError(
                _("Butir dari template hanya dapat diubah oleh Project/Service Manager.")
            )
        if "is_mandatory" in vals:
            raise AccessError(
                _("Status wajib/opsional butir QC hanya dapat diatur oleh Project/Service Manager.")
            )

    def _verification_vals(self, is_verified):
        if is_verified:
            return {"verified_by_id": self.env.user.id, "verified_at": fields.Datetime.now()}
        return {"verified_by_id": False, "verified_at": False}

    @api.model_create_multi
    def create(self, vals_list):
        is_editor = self._is_template_editor()
        for vals in vals_list:
            if not is_editor and (
                vals.get("template_line_id")
                or vals.get("source_type", "internal") != "po_special"
            ):
                raise AccessError(
                    _(
                        "Supervisor hanya dapat menambahkan butir pemeriksaan bersumber 'Kriteria Khusus PO'. "
                        "Butir standar internal hanya dapat ditambahkan oleh Project/Service Manager."
                    )
                )
            if vals.get("task_id"):
                task = self.env["yorkjaya.task"].browse(vals["task_id"])
                self._check_qc_operator_permission(task)
            if "is_verified" in vals:
                vals.update(self._verification_vals(vals["is_verified"]))

        records = super().create(vals_list)
        records._check_not_frozen()

        for rec, vals in zip(records, vals_list):
            if not self.env.su:
                allowed_states = QC_APPLY_STATES if is_editor else QC_FILL_STATES
                if rec.task_id.state not in allowed_states:
                    if not is_editor:
                        raise UserError(
                            _(
                                "Butir pemeriksaan QC tambahan hanya dapat ditambahkan oleh Supervisor saat task '%(task)s' berstatus Siap QC.",
                                task=rec.task_id.display_name,
                            )
                        )
                    raise UserError(
                        _(
                            "Butir QC baru tidak dapat ditambahkan saat task '%(task)s' berstatus %(state)s.",
                            task=rec.task_id.display_name,
                            state=rec.task_id.state,
                        )
                    )
            if self._is_filling(vals):
                rec._check_task_fillable()
        return records

    def write(self, vals):
        self._check_qc_operator_permission(self.mapped("task_id"))
        self._check_not_frozen()
        self._check_template_items_locked(vals)
        if self._is_filling(vals):
            self._check_task_fillable()
        if "is_verified" in vals:
            vals = dict(vals, **self._verification_vals(vals["is_verified"]))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_guard(self):
        self._check_qc_operator_permission(self.mapped("task_id"))
        self._check_not_frozen()
        if not self._is_template_editor():
            if self.filtered(lambda r: r.template_line_id or r.source_type != "po_special"):
                raise AccessError(
                    _(
                        "Butir QC dari template standar hanya dapat dihapus oleh Project/Service Manager. "
                        "Supervisor hanya dapat menghapus butir 'Kriteria Khusus PO' yang ia tambahkan."
                    )
                )

    def action_mark_verified(self):
        """markVerified (MS 4 Tabel 1.38)."""
        self._check_qc_operator_permission(self.mapped("task_id"))
        self.write({"is_verified": True})


class YorkjayaTaskQc(models.Model):
    _inherit = "yorkjaya.task"

    project_work_type = fields.Selection(related="project_id.work_type", string="Jenis Pekerjaan")
    qc_template_id = fields.Many2one(
        "yorkjaya.qc.template",
        string="Template QC",
        tracking=True,
        domain="[('work_type', '=', project_work_type)]",
        help="Template QC sesuai jenis pekerjaan proyek. Terisi otomatis saat proyek dipilih "
        "dan butirnya diterapkan ke Checklist QC ketika task disimpan.",
    )
    qc_result_ids = fields.One2many("yorkjaya.qc.result", "task_id", string="Checklist QC")
    qc_round = fields.Integer(
        string="Putaran QC",
        default=1,
        readonly=True,
        copy=False,
        help="Bertambah setiap kali task dikembalikan ke pengerjaan setelah QC/BAPP (QC ulang).",
    )
    qc_item_count = fields.Integer(string="Jumlah Butir QC", compute="_compute_qc_status", store=True)
    qc_mandatory_count = fields.Integer(string="Butir Wajib", compute="_compute_qc_status", store=True)
    qc_mandatory_passed_count = fields.Integer(
        string="Butir Wajib Lulus", compute="_compute_qc_status", store=True
    )
    qc_status = fields.Selection(
        [
            ("none", "Belum Ada Checklist"),
            ("in_progress", "Belum Lengkap"),
            ("needs_fix", "Perlu Perbaikan"),
            ("passed", "Lulus & Terverifikasi"),
        ],
        string="Status QC",
        compute="_compute_qc_status",
        store=True,
    )

    @api.depends(
        "qc_result_ids",
        "qc_result_ids.is_mandatory",
        "qc_result_ids.result_status",
        "qc_result_ids.is_verified",
    )
    def _compute_qc_status(self):
        for task in self:
            items = task.qc_result_ids
            mandatory = items.filtered("is_mandatory")
            passed = mandatory.filtered(lambda r: r.result_status == "pass" and r.is_verified)
            task.qc_item_count = len(items)
            task.qc_mandatory_count = len(mandatory)
            task.qc_mandatory_passed_count = len(passed)
            if not items:
                task.qc_status = "none"
            elif any(r.result_status == "fail" for r in mandatory):
                task.qc_status = "needs_fix"
            elif mandatory and len(passed) == len(mandatory):
                task.qc_status = "passed"
            else:
                task.qc_status = "in_progress"

    @api.onchange("project_id")
    def _onchange_project_qc_template(self):
        """Pilih template default sesuai jenis pekerjaan saat proyek dipilih di formulir."""
        for task in self:
            work_type = task.project_id.work_type
            if work_type and task.qc_template_id.work_type != work_type:
                task.qc_template_id = self.env["yorkjaya.qc.template"]._get_default_for_work_type(work_type)

    def _prepare_qc_result_vals(self, template):
        self.ensure_one()
        existing_lines = self.qc_result_ids.template_line_id
        return [
            {
                "task_id": self.id,
                "template_line_id": line.id,
                "sequence": line.sequence,
                "item_name": line.name,
                "acceptance_criteria": line.pass_criteria,
                "is_mandatory": line.is_mandatory,
                "source_type": "internal",
            }
            for line in template.line_ids
            if line not in existing_lines
        ]

    def _apply_qc_template(self):
        vals_list = []
        for task in self:
            if task.qc_template_id:
                vals_list += task._prepare_qc_result_vals(task.qc_template_id)
        if vals_list:
            self.env["yorkjaya.qc.result"].sudo().create(vals_list)

    @api.model_create_multi
    def create(self, vals_list):
        tasks = super().create(vals_list)
        tasks.filtered("qc_template_id")._apply_qc_template()
        return tasks

    def action_apply_qc_template(self):
        """Tombol 'Terapkan Template QC': tambah butir template yang belum ada (idempoten)."""
        for task in self:
            if task.state not in QC_APPLY_STATES:
                raise UserError(_("Template QC hanya dapat diterapkan sebelum BAPP diajukan."))
            if not task.qc_template_id:
                task.qc_template_id = self.env["yorkjaya.qc.template"]._get_default_for_work_type(
                    task.project_id.work_type
                )
            if not task.qc_template_id:
                raise UserError(
                    _(
                        "Belum ada Template QC aktif untuk jenis pekerjaan proyek '%(project)s'. "
                        "Buat template di menu Konfigurasi > Template Checklist QC.",
                        project=task.project_id.display_name,
                    )
                )
        self._apply_qc_template()

    def write(self, vals):
        if vals.get("state") == "working":
            for task in self.filtered(lambda t: t.state in ("qc_ready", "approved", "bapp_submitted")):
                super(YorkjayaTaskQc, task).write({"qc_round": task.qc_round + 1})
        return super().write(vals)

    def action_complete_qc(self):
        """Supervisor menyelesaikan pemeriksaan: Lulus QC atau kembali ke pengerjaan (Perlu Perbaikan)."""
        self._check_task_operator_permission()
        for task in self:
            if task.state != "qc_ready":
                raise UserError(_("Pemeriksaan QC hanya dapat diselesaikan saat task berstatus Siap QC."))
            mandatory = task.qc_result_ids.filtered("is_mandatory")
            if not mandatory:
                raise UserError(
                    _(
                        "Task '%(task)s' belum memiliki butir QC wajib. Terapkan Template QC terlebih dahulu.",
                        task=task.display_name,
                    )
                )
            failed = mandatory.filtered(lambda r: r.result_status == "fail")
            if failed:
                no_notes = failed.filtered(lambda r: not (r.inspection_notes or "").strip())
                if no_notes:
                    raise UserError(
                        _(
                            "Isi Catatan Pemeriksaan untuk butir yang gagal:\n%(items)s",
                            items="\n".join("- %s" % r.item_name for r in no_notes),
                        )
                    )
                task._qc_return_for_fix(failed)
                continue

            problems = [
                _("- %(item)s: belum diperiksa", item=r.item_name)
                for r in mandatory
                if r.result_status == "pending"
            ] + [
                _("- %(item)s: belum ditandai Terverifikasi", item=r.item_name)
                for r in mandatory
                if r.result_status == "pass" and not r.is_verified
            ]
            if problems:
                raise UserError(
                    _(
                        "Checklist QC task '%(task)s' belum lengkap:\n%(items)s",
                        task=task.display_name,
                        items="\n".join(problems),
                    )
                )

            task.sudo().write({"state": "approved"})
            task._qc_close_fix_activities()
            task.message_post(
                body=_(
                    "Pemeriksaan QC putaran %(round)s: seluruh %(count)s butir wajib LULUS dan terverifikasi.",
                    round=task.qc_round,
                    count=len(mandatory),
                ),
                subtype_xmlid="mail.mt_note",
            )
        return True

    def _qc_close_fix_activities(self):
        """Tandai selesai aktivitas "Perbaikan hasil QC" yang masih terbuka setelah QC ulang lulus."""
        summary = _("Perbaikan hasil QC")
        for task in self:
            fix_activities = task.activity_ids.filtered(lambda a: a.summary == summary)
            if fix_activities:
                fix_activities.action_feedback(
                    feedback=_("QC ulang putaran %(round)s lulus.", round=task.qc_round)
                )

    def _qc_return_for_fix(self, failed):
        """UC-07 alternatif 4a: tandai Perlu Perbaikan, beri tahu Supervisor, kembali ke pengerjaan."""
        self.ensure_one()
        items = Markup("").join(
            Markup("<li><b>%s</b>: %s</li>") % (r.item_name, r.inspection_notes) for r in failed
        )
        self.message_post(
            body=Markup("<p><b>%s</b></p><ul>%s</ul>")
            % (_("QC putaran %(round)s: Perlu Perbaikan", round=self.qc_round), items),
            subtype_xmlid="mail.mt_note",
        )
        if self.supervisor_id:
            self.activity_schedule(
                "mail.mail_activity_data_todo",
                date_deadline=fields.Date.context_today(self),
                summary=_("Perbaikan hasil QC"),
                note=_("%(count)s butir QC wajib gagal. Perbaiki pekerjaan lalu lakukan QC ulang.", count=len(failed)),
                user_id=self.supervisor_id.id,
            )
        self.sudo().write({"state": "working"})
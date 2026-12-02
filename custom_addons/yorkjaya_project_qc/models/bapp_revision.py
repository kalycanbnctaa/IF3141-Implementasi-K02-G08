"""F-10 / FR-12 / UC-10: Tindak Lanjut Perbaikan atas Penolakan BAPP."""

from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import plaintext2html


class YorkjayaBappRevisionExt(models.Model):
    _name = "yorkjaya.bapp"
    _inherit = ["yorkjaya.bapp"]

    followup_ids = fields.One2many(
        "yorkjaya.bapp.revision",
        "bapp_id",
        string="Daftar Tindak Lanjut Perbaikan",
    )
    followup_count = fields.Integer(
        string="Jumlah Butir Perbaikan",
        compute="_compute_followup_stats",
        store=True,
    )
    all_revisions_completed = fields.Boolean(
        string="Seluruh Perbaikan Terverifikasi",
        compute="_compute_followup_stats",
        store=True,
    )
    invoice_ids = fields.One2many(
        "yorkjaya.invoice",
        "bapp_id",
        string="Daftar Invoice",
    )
    invoice_id = fields.Many2one(
        "yorkjaya.invoice",
        string="Dokumen Invoice",
        compute="_compute_invoice_id",
        store=True,
    )

    @api.depends("followup_ids", "followup_ids.fix_status")
    def _compute_followup_stats(self):
        for rec in self:
            items = rec.followup_ids
            rec.followup_count = len(items)
            rec.all_revisions_completed = bool(items) and all(
                item.fix_status == "verified" for item in items
            )

    @api.depends("invoice_ids", "invoice_ids.state")
    def _compute_invoice_id(self):
        for rec in self:
            active_inv = rec.invoice_ids.filtered(lambda inv: inv.state != "cancelled")
            rec.invoice_id = active_inv[:1].id if active_inv else False

    def action_open_reject_wizard(self):
        self.ensure_one()
        self._check_bapp_operator_permission()
        if self.acceptance_status != "submitted":
            raise UserError(
                _("Penolakan hanya dapat dicatat untuk BAPP berstatus Diajukan ke Pelanggan.")
            )
        return {
            "name": _("Catat Penolakan BAPP & Tindak Lanjut"),
            "type": "ir.actions.act_window",
            "res_model": "yorkjaya.bapp.reject.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_bapp_id": self.id,
                "default_customer_representative": self.customer_representative or "",
                "default_rejection_notes": self.rejection_notes or "",
            },
        }

    def _return_task_and_project_to_work(self):
        """Mengembalikan task dan proyek ke tahap pengerjaan serta mereset hasil & verifikasi QC."""
        self.ensure_one()
        self.task_id.sudo().write({"state": "working"})
        self.project_id._ymb_sync_operational_state()
        qc_items = self.env["yorkjaya.qc.result"].sudo().search(
            [("task_id", "=", self.task_id.id)]
        )
        if qc_items:
            qc_items.write({"is_verified": False, "result_status": "pending"})

    def _apply_bapp_rejection(self, pic_user=False, deadline_date=False, assign_immediately=False):
        """Helper tunggal penolakan BAPP (dipakai oleh wizard maupun tombol langsung di form BAPP)."""
        self.ensure_one()
        self._validate_rejection_inputs()
        resp_date = self._execute_rejection_state_transition()

        lines = [line.strip() for line in self.rejection_notes.splitlines() if line.strip()]
        existing_items = set(self.followup_ids.mapped("item_to_fix"))
        created_revisions = self.env["yorkjaya.bapp.revision"]
        for item_desc in lines:
            if item_desc in existing_items:
                continue
            rev_vals = {
                "bapp_id": self.id,
                "project_id": self.project_id.id,
                "task_id": self.task_id.id,
                "item_to_fix": item_desc,
            }
            if pic_user:
                rev_vals["pic_user_id"] = pic_user.id
            if deadline_date:
                rev_vals["deadline_date"] = deadline_date
            if assign_immediately and pic_user and deadline_date:
                rev_vals["fix_status"] = "assigned"
                rev_vals["assigned_by_id"] = self.env.user.id
            created_revisions |= self.env["yorkjaya.bapp.revision"].sudo().create(rev_vals)

        manager = self.project_id.manager_id
        note_html = plaintext2html(self.rejection_notes)
        self.message_post(
            body=Markup("<p><b>%s</b></p>%s")
            % (
                _(
                    "BAPP %(bapp)s DITOLAK oleh %(rep)s pada %(date)s. Task dikembalikan ke tahap Pengerjaan.",
                    bapp=self.name,
                    rep=self.customer_representative,
                    date=fields.Date.to_string(resp_date),
                ),
                note_html,
            )
        )
        if manager and not (assign_immediately and pic_user and deadline_date):
            self.activity_schedule(
                "mail.mail_activity_data_todo",
                date_deadline=fields.Date.context_today(self),
                summary=_("Penolakan BAPP: tetapkan PIC & tenggat perbaikan"),
                note=note_html,
                user_id=manager.id,
            )
        return created_revisions

    def action_record_rejected(self):
        """Menjalankan alur penolakan BAPP tunggal tanpa duplikasi transisi maupun record revisi."""
        for rec in self:
            rec._apply_bapp_rejection()
        return True

    def action_resubmit_after_revision(self):
        """Menerbitkan dokumen BAPP revisi baru setelah seluruh perbaikan lulus QC ulang (FR-12)."""
        self.ensure_one()
        self._check_bapp_operator_permission()
        if self.acceptance_status != "rejected":
            raise UserError(
                _(
                    "Pengajuan BAPP ulang hanya dapat dibuat dari dokumen BAPP yang berstatus Ditolak."
                )
            )
        if not self.followup_ids or not self.all_revisions_completed:
            raise UserError(
                _(
                    "Seluruh butir tindak lanjut perbaikan pada BAPP '%(bapp)s' wajib diselesaikan "
                    "dan diverifikasi lulus QC ulang sebelum membuat BAPP revisi baru.",
                    bapp=self.name,
                )
            )
        self.task_id.check_stage_gate_qc()
        if self.task_id.state != "approved":
            raise UserError(
                _(
                    "Status pekerjaan masih '%(state)s'. Tekan 'Selesaikan Pemeriksaan QC' pada paket pekerjaan "
                    "hingga berstatus 'Lolos QC' sebelum membuat BAPP revisi baru.",
                    state=self.task_id.state,
                )
            )
        existing_active = self.task_id.bapp_ids.filtered(
            lambda b: b.acceptance_status in ("draft", "submitted", "approved")
        )
        if existing_active:
            new_bapp = existing_active[0]
        else:
            next_rev = (
                max(self.task_id.bapp_ids.mapped("revision_count") or [self.revision_count]) + 1
            )
            new_bapp = self.env["yorkjaya.bapp"].create(
                {
                    "project_id": self.project_id.id,
                    "task_id": self.task_id.id,
                    "supervisor_id": self.task_id.supervisor_id.id or self.env.user.id,
                    "revision_count": next_rev,
                    "work_summary": _(
                        "Pekerjaan '%(task)s' pada proyek '%(project)s' telah diperbaiki atas catatan revisi "
                        "BAPP sebelumnya dan lulus verifikasi Quality Control ulang.",
                        task=self.task_id.name,
                        project=self.project_id.name,
                    ),
                }
            )
        return {
            "name": _("Dokumen BAPP Revisi"),
            "type": "ir.actions.act_window",
            "res_model": "yorkjaya.bapp",
            "view_mode": "form",
            "res_id": new_bapp.id,
            "target": "current",
        }


class YorkjayaTaskRevisionExt(models.Model):
    _inherit = "yorkjaya.task"

    bapp_revision_ids = fields.One2many(
        "yorkjaya.bapp.revision",
        "task_id",
        string="Riwayat Perbaikan BAPP",
    )
    active_revision_count = fields.Integer(
        string="Perbaikan Aktif",
        compute="_compute_active_revision_count",
    )

    @api.depends("bapp_revision_ids.fix_status")
    def _compute_active_revision_count(self):
        for task in self:
            task.active_revision_count = len(
                task.bapp_revision_ids.filtered(lambda r: r.fix_status != "verified")
            )


class YorkjayaBappRevision(models.Model):
    _name = "yorkjaya.bapp.revision"
    _description = "Tindak Lanjut Perbaikan Penolakan BAPP"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "deadline_date asc, id desc"

    code = fields.Char(
        string="Kode Revisi",
        required=True,
        copy=False,
        readonly=True,
        default=lambda self: _("New"),
    )
    bapp_id = fields.Many2one(
        "yorkjaya.bapp",
        string="Dokumen BAPP Ditolak",
        required=True,
        ondelete="cascade",
        tracking=True,
    )
    project_id = fields.Many2one(
        "yorkjaya.project",
        string="Proyek / PO",
        required=True,
        ondelete="cascade",
        tracking=True,
    )
    task_id = fields.Many2one(
        "yorkjaya.task",
        string="Paket Pekerjaan (Task)",
        required=True,
        ondelete="cascade",
        tracking=True,
    )
    revision_round = fields.Integer(
        string="Siklus Revisi Ke-",
        related="bapp_id.revision_count",
        store=True,
        readonly=True,
    )
    item_to_fix = fields.Text(
        string="Butir Catatan Penolakan / Perbaikan",
        required=True,
        tracking=True,
    )
    pic_user_id = fields.Many2one(
        "res.users",
        string="PIC Perbaikan",
        tracking=True,
        help="Supervisor atau personel yang ditugaskan Project Manager untuk menindaklanjuti perbaikan.",
    )
    assigned_by_id = fields.Many2one(
        "res.users",
        string="Ditetapkan Oleh",
        readonly=True,
        tracking=True,
    )
    deadline_date = fields.Date(
        string="Batas Waktu Perbaikan",
        tracking=True,
    )
    repair_notes = fields.Text(
        string="Catatan Hasil Perbaikan Lapangan",
        tracking=True,
    )
    repair_photo = fields.Binary(
        string="Foto Bukti Perbaikan",
        attachment=True,
    )
    repair_photo_filename = fields.Char(
        string="Nama File Foto Perbaikan",
    )
    completion_date = fields.Date(
        string="Tanggal Selesai Perbaikan",
        readonly=True,
        tracking=True,
    )
    re_qc_notes = fields.Text(
        string="Catatan Verifikasi QC Ulang",
        tracking=True,
    )
    re_qc_passed = fields.Boolean(
        string="Lulus QC Ulang",
        default=False,
        tracking=True,
    )
    fix_status = fields.Selection(
        [
            ("open", "Menunggu Penugasan PIC"),
            ("assigned", "Dalam Perbaikan"),
            ("fixed", "Selesai Diperbaiki"),
            ("verified", "Terverifikasi QC Ulang"),
        ],
        string="Status Tindak Lanjut",
        default="open",
        required=True,
        tracking=True,
    )

    @api.constrains("deadline_date", "project_id")
    def _check_deadline_date(self):
        for rec in self:
            if (
                rec.deadline_date
                and rec.project_id.start_date
                and rec.deadline_date < rec.project_id.start_date
            ):
                raise ValidationError(
                    _("Batas waktu perbaikan tidak boleh lebih awal dari tanggal mulai proyek.")
                )

    @api.constrains("bapp_id")
    def _check_bapp_rejected(self):
        for rec in self:
            if rec.bapp_id and rec.bapp_id.acceptance_status != "rejected":
                raise ValidationError(
                    _(
                        "Tindak lanjut perbaikan hanya dapat dibuat untuk dokumen BAPP yang berstatus Ditolak."
                    )
                )

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("bapp_id"):
                bapp = self.env["yorkjaya.bapp"].sudo().browse(vals["bapp_id"])
                if not bapp.exists() or bapp.acceptance_status != "rejected":
                    raise ValidationError(
                        _(
                            "Tindak lanjut perbaikan hanya dapat dibuat pada BAPP yang berstatus Ditolak."
                        )
                    )
                if not self._is_manager_or_admin():
                    allowed_users = bapp.supervisor_id | bapp.task_id.supervisor_id
                    if self.env.user not in allowed_users:
                        raise AccessError(
                            _(
                                "Anda tidak berwenang membuat butir perbaikan untuk dokumen BAPP '%(bapp)s'.",
                                bapp=bapp.name,
                            )
                        )
                vals["project_id"] = bapp.project_id.id
                vals["task_id"] = bapp.task_id.id
            if vals.get("code", _("New")) == _("New"):
                vals["code"] = (
                    self.env["ir.sequence"].next_by_code("yorkjaya.bapp.revision")
                    or _("New")
                )
        records = super().create(vals_list)
        for rec in records.filtered(lambda r: r.fix_status == "assigned" and r.pic_user_id):
            rec._schedule_pic_activity()
        return records

    def write(self, vals):
        if not self.env.su:
            if "fix_status" in vals:
                raise UserError(
                    _(
                        "Status tindak lanjut perbaikan tidak dapat diubah secara langsung. Gunakan tombol aksi resmi yang tersedia."
                    )
                )
            if "bapp_id" in vals or "project_id" in vals or "task_id" in vals:
                raise UserError(
                    _(
                        "Referensi BAPP, Proyek, dan Task pada butir perbaikan tidak dapat diubah setelah dibuat."
                    )
                )
            manager_only_fields = {"pic_user_id", "deadline_date", "item_to_fix", "assigned_by_id"}
            if manager_only_fields & set(vals.keys()):
                self._check_manager_permission()
        return super().write(vals)

    def _schedule_pic_activity(self):
        self.ensure_one()
        if not self.pic_user_id:
            return
        deadline = self.deadline_date or fields.Date.context_today(self)
        self.activity_schedule(
            "mail.mail_activity_data_todo",
            date_deadline=deadline,
            summary=_("Tugas Perbaikan Penolakan BAPP"),
            note=plaintext2html(self.item_to_fix or ""),
            user_id=self.pic_user_id.id,
        )

    def _is_manager_or_admin(self):
        return (
            self.env.su
            or self.env.user.has_group("yorkjaya_project_qc.group_yorkjaya_manager")
            or self.env.user.has_group("base.group_system")
        )

    def _check_manager_permission(self):
        if not self._is_manager_or_admin():
            raise AccessError(
                _("Hanya Project Manager atau Administrator yang berwenang melakukan tindakan ini.")
            )

    def _check_revision_operator_permission(self):
        """Memastikan hanya PIC perbaikan, Supervisor task terkait, atau Project Manager/Admin
        yang dapat menindaklanjuti butir revisi BAPP.
        """
        if self._is_manager_or_admin():
            return
        user = self.env.user
        for rec in self:
            allowed_users = rec.pic_user_id | rec.task_id.supervisor_id
            if user not in allowed_users:
                raise AccessError(
                    _(
                        "Akses ditolak: Anda bukan PIC perbaikan maupun Supervisor untuk task '%(task)s'.",
                        task=rec.task_id.name,
                    )
                )

    def action_assign_pic(self):
        """UC-10: Project Manager menetapkan PIC & batas waktu perbaikan (open -> assigned)."""
        self._check_manager_permission()
        for rec in self:
            if rec.fix_status != "open":
                raise UserError(
                    _(
                        "Penetapan PIC hanya dapat dilakukan pada butir perbaikan berstatus Menunggu Penugasan PIC."
                    )
                )
            if not rec.pic_user_id:
                raise ValidationError(
                    _("PIC Perbaikan wajib dipilih sebelum menugaskan perbaikan.")
                )
            if not rec.deadline_date:
                raise ValidationError(
                    _("Batas Waktu Perbaikan wajib diisi sebelum menugaskan perbaikan.")
                )
            rec.sudo().write(
                {
                    "fix_status": "assigned",
                    "assigned_by_id": self.env.user.id,
                }
            )
            rec._schedule_pic_activity()
            rec.message_post(
                body=Markup("<p>%s</p>")
                % _(
                    "Perbaikan '%(code)s' ditugaskan kepada %(pic)s dengan batas waktu %(deadline)s.",
                    code=rec.code,
                    pic=rec.pic_user_id.name,
                    deadline=fields.Date.to_string(rec.deadline_date),
                )
            )
        return True

    def action_mark_fixed(self):
        """UC-10: Supervisor menyelesaikan perbaikan fisik lapangan (assigned -> fixed)."""
        self._check_revision_operator_permission()
        for rec in self:
            if rec.fix_status != "assigned":
                raise UserError(
                    _(
                        "Hanya butir perbaikan berstatus Dalam Perbaikan yang dapat ditandai selesai diperbaiki."
                    )
                )
            if not rec.repair_notes or not rec.repair_notes.strip():
                raise ValidationError(
                    _(
                        "Catatan hasil perbaikan lapangan wajib diisi sebagai bukti tindak lanjut perbaikan."
                    )
                )
            today = fields.Date.context_today(rec)
            rec.sudo().write(
                {
                    "fix_status": "fixed",
                    "completion_date": today,
                }
            )
            rec.activity_feedback(["mail.mail_activity_data_todo"])
            rec.message_post(
                body=Markup("<p>%s</p>")
                % _(
                    "Butir perbaikan '%(code)s' selesai dikerjakan di lapangan pada %(date)s. Menunggu QC ulang.",
                    code=rec.code,
                    date=fields.Date.to_string(today),
                )
            )
            siblings = rec.bapp_id.followup_ids
            if siblings and all(item.fix_status in ("fixed", "verified") for item in siblings):
                if rec.task_id.state == "working":
                    rec.task_id.sudo().write({"state": "qc_ready"})
                rec.project_id._ymb_sync_operational_state()
        return True

    def action_verify_re_qc(self):
        """UC-10: Project/Service Manager memverifikasi kelulusan QC ulang (fixed -> verified).
        Dibatasi ke Manager agar pelaksana perbaikan tidak memverifikasi pekerjaannya sendiri.
        """
        self._check_manager_permission()
        for rec in self:
            if rec.fix_status != "fixed":
                raise UserError(
                    _(
                        "Verifikasi QC ulang hanya dapat dilakukan setelah perbaikan ditandai Selesai Diperbaiki."
                    )
                )
            rec.task_id.check_stage_gate_qc()
            rec.sudo().write(
                {
                    "fix_status": "verified",
                    "re_qc_passed": True,
                }
            )
            rec.message_post(
                body=Markup("<p>%s</p>")
                % _(
                    "Butir perbaikan '%(code)s' telah LULUS verifikasi QC ulang oleh %(user)s.",
                    code=rec.code,
                    user=self.env.user.name,
                )
            )
            siblings = rec.bapp_id.followup_ids
            if siblings and all(item.fix_status == "verified" for item in siblings):
                if rec.task_id.state == "working":
                    rec.task_id.sudo().write({"state": "qc_ready"})
        return True

    def action_reopen_repair(self):
        """Mengembalikan butir perbaikan ke pengerjaan jika hasil QC ulang belum memenuhi standar."""
        self._check_manager_permission()
        for rec in self:
            if rec.fix_status not in ("fixed", "verified"):
                raise UserError(
                    _(
                        "Hanya butir berstatus Selesai Diperbaiki atau Terverifikasi yang dapat dibuka ulang."
                    )
                )
            rec.sudo().write(
                {
                    "fix_status": "assigned",
                    "re_qc_passed": False,
                }
            )
            rec.bapp_id._return_task_and_project_to_work()
            rec.message_post(
                body=Markup("<p>%s</p>")
                % _(
                    "Butir perbaikan '%(code)s' dibuka ulang oleh %(user)s karena belum memenuhi standar QC ulang.",
                    code=rec.code,
                    user=self.env.user.name,
                )
            )
        return True
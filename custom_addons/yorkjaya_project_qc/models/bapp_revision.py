"""F-10 / FR-12 / UC-10: Tindak Lanjut Perbaikan atas Penolakan BAPP."""

from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import plaintext2html

_HAS_BASE_BAPP = any(
    getattr(cls, "_name", None) == "yorkjaya.bapp"
    for cls in models.MetaModel.module_to_models.get("yorkjaya_project_qc", [])
)


class YorkjayaBapp(models.Model):
    _name = "yorkjaya.bapp"
    _description = "Berita Acara Penyelesaian Pekerjaan (BAPP)"
    _inherit = (
        ["yorkjaya.bapp", "mail.thread", "mail.activity.mixin"]
        if _HAS_BASE_BAPP
        else ["mail.thread", "mail.activity.mixin"]
    )
    _order = "create_date desc, id desc"

    if not _HAS_BASE_BAPP:
        name = fields.Char(
            string="Nomor Dokumen BAPP",
            required=True,
            copy=False,
            readonly=True,
            default=lambda self: _("New"),
            tracking=True,
        )
        project_id = fields.Many2one(
            "yorkjaya.project",
            string="Proyek",
            required=True,
            ondelete="cascade",
            tracking=True,
        )
        task_id = fields.Many2one(
            "yorkjaya.task",
            string="Task Pekerjaan",
            required=True,
            ondelete="cascade",
            tracking=True,
        )
        customer_name = fields.Char(
            string="Pelanggan",
            compute="_compute_project_info",
            store=True,
        )
        po_number = fields.Char(
            string="Nomor PO",
            compute="_compute_project_info",
            store=True,
        )
        supervisor_id = fields.Many2one(
            "res.users",
            string="Supervisor Pelaksana",
            default=lambda self: self.env.user,
            required=True,
            tracking=True,
        )
        revision_count = fields.Integer(
            string="Revisi Ke-",
            default=1,
            readonly=True,
            tracking=True,
        )
        submission_date = fields.Date(
            string="Tanggal Pengajuan",
            tracking=True,
        )
        work_summary = fields.Text(
            string="Uraian Penyelesaian Pekerjaan",
            required=True,
            default=lambda self: _(
                "Pekerjaan lapangan telah selesai dilaksanakan dan lulus pemeriksaan Quality Control internal."
            ),
        )
        acceptance_status = fields.Selection(
            [
                ("draft", "Draft"),
                ("submitted", "Diajukan ke Pelanggan"),
                ("approved", "Disetujui"),
                ("rejected", "Ditolak"),
            ],
            string="Status BAPP",
            default="draft",
            required=True,
            tracking=True,
        )
        customer_representative = fields.Char(
            string="Nama Perwakilan Pelanggan",
            tracking=True,
        )
        customer_response_date = fields.Date(
            string="Tanggal Respons Pelanggan",
            tracking=True,
        )
        signed_bapp_file = fields.Binary(
            string="File BAPP Bertanda Tangan (PDF/Gambar)",
            attachment=True,
        )
        signed_bapp_filename = fields.Char(
            string="Nama File BAPP TTD",
        )
        rejection_notes = fields.Text(
            string="Catatan Penolakan Pelanggan (Satu Butir Per Baris)",
            tracking=True,
        )

        @api.depends("project_id", "project_id.client_name", "project_id.po_number")
        def _compute_project_info(self):
            for rec in self:
                rec.customer_name = rec.project_id.client_name or "-" if rec.project_id else False
                rec.po_number = rec.project_id.po_number or "-" if rec.project_id else False

        @api.model_create_multi
        def create(self, vals_list):
            for vals in vals_list:
                if vals.get("name", _("New")) == _("New"):
                    vals["name"] = self.env["ir.sequence"].next_by_code("yorkjaya.bapp") or _("New")
            return super().create(vals_list)

        def action_submit_to_customer(self):
            for rec in self:
                if rec.acceptance_status != "draft":
                    raise UserError(_("Hanya dokumen BAPP berstatus Draft yang dapat diajukan ke pelanggan."))
                if hasattr(rec.task_id, "check_stage_gate_qc"):
                    rec.task_id.check_stage_gate_qc()
                elif rec.task_id.state not in ("qc_ready", "approved"):
                    raise UserError(
                        _(
                            "Task '%(task)s' belum lulus pemeriksaan Quality Control sehingga BAPP belum dapat diajukan.",
                            task=rec.task_id.name,
                        )
                    )
                today = fields.Date.context_today(rec)
                rec.write({"acceptance_status": "submitted", "submission_date": today})
                rec.project_id.sudo().write({"state": "bapp_submitted"})
                rec.message_post(
                    body=Markup("<p>%s</p>")
                    % _(
                        "Dokumen BAPP %(bapp)s telah diajukan kepada pelanggan pada %(date)s.",
                        bapp=rec.name,
                        date=fields.Date.to_string(today),
                    )
                )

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
            rec.all_revisions_completed = bool(items) and all(item.fix_status == "verified" for item in items)

    @api.depends("invoice_ids", "invoice_ids.state")
    def _compute_invoice_id(self):
        for rec in self:
            active_inv = rec.invoice_ids.filtered(lambda inv: inv.state != "cancelled")
            rec.invoice_id = active_inv[:1].id if active_inv else False

    def action_open_reject_wizard(self):
        self.ensure_one()
        if self.acceptance_status != "submitted":
            raise UserError(_("Penolakan hanya dapat dicatat untuk BAPP berstatus Diajukan ke Pelanggan."))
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

    def action_record_approved(self):
        if _HAS_BASE_BAPP:
            res = super().action_record_approved()
            for rec in self:
                self.env["yorkjaya.invoice"].sudo().create_draft_from_bapp(rec)
            return res

        for rec in self:
            if rec.acceptance_status != "submitted":
                raise UserError(_("Persetujuan hanya dapat dicatat untuk BAPP berstatus Diajukan ke Pelanggan."))
            if not rec.customer_representative or not rec.customer_representative.strip():
                raise ValidationError(_("Nama Perwakilan Pelanggan wajib diisi sebelum mencatat persetujuan BAPP."))
            if not rec.signed_bapp_file:
                raise ValidationError(
                    _("Berkas BAPP yang telah ditandatangani pelanggan wajib diunggah terlebih dahulu.")
                )
            resp_date = rec.customer_response_date or fields.Date.context_today(rec)
            rec.write(
                {
                    "acceptance_status": "approved",
                    "customer_response_date": resp_date,
                }
            )
            if "approved" in dict(rec.task_id._fields["state"].selection):
                rec.task_id.sudo().write({"state": "approved"})
            self.env["yorkjaya.invoice"].sudo().create_draft_from_bapp(rec)
            rec.message_post(
                body=Markup("<p>%s</p>")
                % _(
                    "BAPP %(bapp)s telah DISETUJUI oleh perwakilan pelanggan (%(rep)s) pada %(date)s.",
                    bapp=rec.name,
                    rep=rec.customer_representative,
                    date=fields.Date.to_string(resp_date),
                )
            )
        return True

    def _return_task_and_project_to_work(self):
        """Mengembalikan task dan proyek ke tahap pengerjaan serta mereset verifikasi QC."""
        self.ensure_one()
        task_states = dict(self.task_id._fields["state"].selection)
        if "working" in task_states:
            self.task_id.sudo().write({"state": "working"})
        elif "in_progress" in task_states:
            self.task_id.sudo().write({"state": "in_progress"})

        proj_states = dict(self.project_id._fields["state"].selection)
        if "in_progress" in proj_states:
            self.project_id.sudo().write({"state": "in_progress"})

        if "yorkjaya.qc.result" in self.env:
            qc_items = self.env["yorkjaya.qc.result"].sudo().search([("task_id", "=", self.task_id.id)])
            if qc_items and "is_verified" in qc_items._fields:
                qc_items.write({"is_verified": False})

    def _apply_bapp_rejection(self, pic_user=False, deadline_date=False, assign_immediately=False):
        """Mencatat penolakan BAPP, membuat butir revisi idempoten, dan mengirim notifikasi."""
        self.ensure_one()
        if self.acceptance_status != "submitted":
            raise UserError(_("Penolakan hanya dapat dicatat untuk BAPP berstatus Diajukan ke Pelanggan."))
        if not self.customer_representative or not self.customer_representative.strip():
            raise ValidationError(_("Nama Perwakilan Pelanggan wajib diisi sebelum mencatat penolakan BAPP."))
        if not self.rejection_notes or not self.rejection_notes.strip():
            raise ValidationError(
                _("Catatan penolakan pelanggan wajib diisi (tuliskan satu butir perbaikan per baris).")
            )

        resp_date = self.customer_response_date or fields.Date.context_today(self)
        self.write(
            {
                "acceptance_status": "rejected",
                "customer_response_date": resp_date,
            }
        )
        self._return_task_and_project_to_work()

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
            created_revisions |= self.env["yorkjaya.bapp.revision"].create(rev_vals)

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
        if _HAS_BASE_BAPP:
            res = super().action_record_rejected()
            for rec in self:
                rec._return_task_and_project_to_work()
                if rec.project_id.manager_id:
                    rec.activity_schedule(
                        "mail.mail_activity_data_todo",
                        date_deadline=fields.Date.context_today(rec),
                        summary=_("Penolakan BAPP: tetapkan PIC & tenggat perbaikan"),
                        note=plaintext2html(rec.rejection_notes or ""),
                        user_id=rec.project_id.manager_id.id,
                    )
            return res

        for rec in self:
            rec._apply_bapp_rejection()
        return True

    def action_resubmit_after_revision(self):
        """Menerbitkan dokumen BAPP revisi baru setelah seluruh perbaikan lulus QC ulang (FR-12)."""
        self.ensure_one()
        if self.acceptance_status != "rejected":
            raise UserError(_("Pengajuan BAPP ulang hanya dapat dibuat dari dokumen BAPP yang berstatus Ditolak."))
        if not self.followup_ids or not self.all_revisions_completed:
            raise UserError(
                _(
                    "Seluruh butir tindak lanjut perbaikan pada BAPP '%(bapp)s' wajib diselesaikan "
                    "dan diverifikasi lulus QC ulang sebelum membuat BAPP revisi baru.",
                    bapp=self.name,
                )
            )
        if hasattr(self.task_id, "check_stage_gate_qc"):
            self.task_id.check_stage_gate_qc()
        elif self.task_id.state not in ("qc_ready", "approved"):
            raise UserError(
                _(
                    "Task '%(task)s' wajib melalui pemeriksaan QC ulang terlebih dahulu.",
                    task=self.task_id.name,
                )
            )

        existing_active = self.task_id.bapp_ids.filtered(
            lambda b: b.acceptance_status in ("draft", "submitted", "approved")
        )
        if existing_active:
            new_bapp = existing_active[0]
        else:
            next_rev = max(self.task_id.bapp_ids.mapped("revision_count") or [self.revision_count]) + 1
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
            if hasattr(new_bapp, "_populate_bapp_snapshot"):
                new_bapp._populate_bapp_snapshot()

        return {
            "name": _("Dokumen BAPP Revisi"),
            "type": "ir.actions.act_window",
            "res_model": "yorkjaya.bapp",
            "view_mode": "form",
            "res_id": new_bapp.id,
            "target": "current",
        }


class YorkjayaTaskRevisionExt(models.Model):
    _name = "yorkjaya.task"
    _inherit = ["yorkjaya.task", "mail.activity.mixin"]

    if not _HAS_BASE_BAPP:
        bapp_ids = fields.One2many("yorkjaya.bapp", "task_id", string="Daftar BAPP")

        def action_open_or_generate_bapp(self):
            self.ensure_one()
            if self.state not in ("qc_ready", "approved"):
                raise UserError(
                    _(
                        "Task '%(task)s' belum siap/lulus pemeriksaan QC sehingga BAPP tidak dapat diterbitkan.",
                        task=self.name,
                    )
                )
            existing_active = self.bapp_ids.filtered(
                lambda b: b.acceptance_status in ("draft", "submitted", "approved")
            )
            if existing_active:
                target_bapp = existing_active[0]
            else:
                rev_num = len(self.bapp_ids) + 1
                target_bapp = self.env["yorkjaya.bapp"].create(
                    {
                        "project_id": self.project_id.id,
                        "task_id": self.id,
                        "supervisor_id": self.supervisor_id.id or self.env.user.id,
                        "revision_count": rev_num,
                    }
                )
            return {
                "name": _("Dokumen BAPP Digital"),
                "type": "ir.actions.act_window",
                "res_model": "yorkjaya.bapp",
                "view_mode": "form",
                "res_id": target_bapp.id,
                "target": "current",
            }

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

    def action_approve_qc(self):
        """Transisi lulus pemeriksaan QC pada task (qc_ready -> approved)."""
        self._transition("qc_ready", "approved")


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
            if rec.deadline_date and rec.project_id.start_date and rec.deadline_date < rec.project_id.start_date:
                raise ValidationError(
                    _("Batas waktu perbaikan tidak boleh lebih awal dari tanggal mulai proyek.")
                )

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("code", _("New")) == _("New"):
                vals["code"] = self.env["ir.sequence"].next_by_code("yorkjaya.bapp.revision") or _("New")
            if vals.get("bapp_id") and (not vals.get("project_id") or not vals.get("task_id")):
                bapp = self.env["yorkjaya.bapp"].browse(vals["bapp_id"])
                vals.setdefault("project_id", bapp.project_id.id)
                vals.setdefault("task_id", bapp.task_id.id)
        records = super().create(vals_list)
        for rec in records.filtered(lambda r: r.fix_status == "assigned" and r.pic_user_id):
            rec._schedule_pic_activity()
        return records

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

    def _check_manager_permission(self):
        if (
            not self.env.is_superuser()
            and not self.env.user.has_group("yorkjaya_project_qc.group_yorkjaya_manager")
            and not self.env.user.has_group("base.group_system")
        ):
            raise AccessError(
                _("Hanya Project Manager yang berwenang menetapkan PIC dan batas waktu perbaikan BAPP.")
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
                raise ValidationError(_("PIC Perbaikan wajib dipilih sebelum menugaskan perbaikan."))
            if not rec.deadline_date:
                raise ValidationError(_("Batas Waktu Perbaikan wajib diisi sebelum menugaskan perbaikan."))

            rec.write(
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
        for rec in self:
            if rec.fix_status != "assigned":
                raise UserError(
                    _("Hanya butir perbaikan berstatus Dalam Perbaikan yang dapat ditandai selesai diperbaiki.")
                )
            if not rec.repair_notes or not rec.repair_notes.strip():
                raise ValidationError(
                    _("Catatan hasil perbaikan lapangan wajib diisi sebagai bukti tindak lanjut perbaikan.")
                )

            today = fields.Date.context_today(rec)
            rec.write(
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
                if "qc_ready" in dict(rec.task_id._fields["state"].selection) and rec.task_id.state == "working":
                    rec.task_id.sudo().write({"state": "qc_ready"})
                if (
                    "qc_review" in dict(rec.project_id._fields["state"].selection)
                    and rec.project_id.state == "in_progress"
                ):
                    rec.project_id.sudo().write({"state": "qc_review"})
        return True

    def action_verify_re_qc(self):
        """UC-10: Verifikasi kelulusan siklus QC ulang atas perbaikan BAPP (fixed -> verified)."""
        for rec in self:
            if rec.fix_status != "fixed":
                raise UserError(
                    _("Verifikasi QC ulang hanya dapat dilakukan setelah perbaikan ditandai Selesai Diperbaiki.")
                )
            if hasattr(rec.task_id, "check_stage_gate_qc") and "yorkjaya.qc.result" in self.env:
                qc_exists = self.env["yorkjaya.qc.result"].search_count([("task_id", "=", rec.task_id.id)])
                if qc_exists:
                    rec.task_id.check_stage_gate_qc()

            rec.write(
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
                if "approved" in dict(rec.task_id._fields["state"].selection):
                    rec.task_id.sudo().write({"state": "approved"})
        return True

    def action_reopen_repair(self):
        """Mengembalikan butir perbaikan ke pengerjaan jika hasil QC ulang belum memenuhi standar."""
        for rec in self:
            if rec.fix_status not in ("fixed", "verified"):
                raise UserError(_("Hanya butir berstatus Selesai Diperbaiki atau Terverifikasi yang dapat dibuka ulang."))
            rec.write(
                {
                    "fix_status": "assigned",
                    "re_qc_passed": False,
                }
            )
            rec.bapp_id._return_task_and_project_to_work()
            rec._schedule_pic_activity()
        return True

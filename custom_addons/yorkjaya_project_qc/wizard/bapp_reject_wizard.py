"""F-10 / FR-12 / UC-10: Wizard pop-up pencatatan penolakan BAPP, PIC revisi, & tenggat."""

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError


class YorkjayaBappRejectWizard(models.TransientModel):
    _name = "yorkjaya.bapp.reject.wizard"
    _description = "Wizard Pencatatan Penolakan BAPP"

    bapp_id = fields.Many2one(
        "yorkjaya.bapp",
        string="Dokumen BAPP",
        required=True,
        ondelete="cascade",
        default=lambda self: self._default_bapp_id(),
    )
    project_id = fields.Many2one(
        "yorkjaya.project",
        string="Proyek / PO",
        related="bapp_id.project_id",
        readonly=True,
    )
    task_id = fields.Many2one(
        "yorkjaya.task",
        string="Paket Pekerjaan",
        related="bapp_id.task_id",
        readonly=True,
    )
    customer_representative = fields.Char(
        string="Perwakilan Pelanggan",
        required=True,
    )
    customer_response_date = fields.Date(
        string="Tanggal Penolakan",
        required=True,
        default=fields.Date.context_today,
    )
    rejection_notes = fields.Text(
        string="Alasan Penolakan / Butir Perbaikan (Satu per Baris)",
        required=True,
    )
    pic_user_id = fields.Many2one(
        "res.users",
        string="PIC Revisi",
        compute="_compute_default_pic",
        store=True,
        readonly=False,
        precompute=True,
        help="Opsional: jika diisi oleh Project Manager beserta batas waktu, perbaikan langsung ditugaskan.",
    )
    deadline_date = fields.Date(
        string="Batas Waktu Perbaikan",
    )

    @api.model
    def _default_bapp_id(self):
        if self.env.context.get("active_model") == "yorkjaya.bapp":
            return self.env.context.get("active_id")
        return False

    @api.depends("bapp_id")
    def _compute_default_pic(self):
        for wizard in self:
            wizard.pic_user_id = wizard.bapp_id.task_id.supervisor_id if wizard.bapp_id else False

    @api.constrains("customer_response_date", "deadline_date")
    def _check_dates(self):
        for wizard in self:
            if (
                wizard.deadline_date
                and wizard.customer_response_date
                and wizard.deadline_date < wizard.customer_response_date
            ):
                raise ValidationError(
                    _("Batas waktu perbaikan tidak boleh lebih awal dari tanggal penolakan BAPP.")
                )

    def action_confirm_reject(self):
        self.ensure_one()
        bapp = self.bapp_id
        if bapp.acceptance_status != "submitted":
            raise UserError(_("Penolakan hanya dapat dicatat untuk BAPP berstatus Diajukan ke Pelanggan."))

        rep_name = (self.customer_representative or "").strip()
        notes = (self.rejection_notes or "").strip()
        if not rep_name:
            raise ValidationError(_("Nama Perwakilan Pelanggan wajib diisi."))
        if not notes:
            raise ValidationError(_("Alasan penolakan / daftar butir perbaikan wajib diisi."))

        bapp.write(
            {
                "customer_representative": rep_name,
                "customer_response_date": self.customer_response_date,
                "rejection_notes": notes,
            }
        )

        is_manager = (
            self.env.is_superuser()
            or self.env.user.has_group("yorkjaya_project_qc.group_yorkjaya_manager")
            or self.env.user.has_group("base.group_system")
        )
        assign_now = bool(is_manager and self.pic_user_id and self.deadline_date)
        bapp._apply_bapp_rejection(
            pic_user=self.pic_user_id,
            deadline_date=self.deadline_date,
            assign_immediately=assign_now,
        )
        return {"type": "ir.actions.act_window_close"}

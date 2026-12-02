from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError


class YorkjayaProject(models.Model):
    _name = "yorkjaya.project"
    _description = "Proyek dan Purchase Order PT Yorkjaya"
    _inherit = ["mail.thread"]
    _order = "create_date desc"

    code = fields.Char(
        string="Kode Proyek",
        required=True,
        copy=False,
        readonly=True,
        default=lambda self: _("New"),
    )
    name = fields.Char(string="Nama Proyek", required=True, tracking=True)
    po_number = fields.Char(string="Nomor PO Klien", required=True, tracking=True)
    client_name = fields.Char(string="Nama Pelanggan", required=True, tracking=True)
    site_location = fields.Char(string="Lokasi Pekerjaan", tracking=True)
    work_type = fields.Selection(
        [
            ("instalasi", "Instalasi Unit"),
            ("insulasi", "Insulasi Pipa/Tangki"),
            ("maintenance", "Maintenance Rutin"),
            ("perbaikan", "Perbaikan / Repair"),
        ],
        string="Jenis Pekerjaan",
        required=True,
        default="instalasi",
        tracking=True,
    )
    scope_of_work = fields.Text(string="Ruang Lingkup & Spesifikasi PO")
    contract_value = fields.Float(
        string="Nilai Kontrak (Rp)",
        tracking=True,
        groups="yorkjaya_project_qc.group_yorkjaya_manager,yorkjaya_project_qc.group_yorkjaya_finance",
    )
    start_date = fields.Date(string="Tanggal Mulai", required=True, default=fields.Date.context_today)
    deadline_date = fields.Date(string="Target Selesai (SLA)", required=True, tracking=True)
    manager_id = fields.Many2one(
        "res.users",
        string="Project Manager",
        default=lambda self: self.env.user,
        required=True,
        tracking=True,
    )
    task_ids = fields.One2many("yorkjaya.task", "project_id", string="Daftar Penugasan")
    state = fields.Selection(
        [
            ("draft", "Draft"),
            ("in_progress", "Pengerjaan"),
            ("qc_review", "Inspeksi QC"),
            ("bapp_submitted", "BAPP Diajukan"),
            ("invoiced", "Penagihan"),
            ("done", "Selesai"),
        ],
        string="Status Proyek",
        default="draft",
        required=True,
        tracking=True,
    )

    _sql_constraints = [
        ("po_number_uniq", "unique(po_number)", "Nomor PO klien harus unik!"),
    ]

    def _is_project_admin_or_manager(self):
        user = self.env.user
        return (
            self.env.su
            or user.has_group("yorkjaya_project_qc.group_yorkjaya_manager")
            or user.has_group("yorkjaya_project_qc.group_yorkjaya_admin")
            or user.has_group("base.group_system")
        )

    def _is_director_or_admin(self):
        return (
            self.env.su
            or self.env.user.has_group("yorkjaya_project_qc.group_yorkjaya_director")
            or self.env.user.has_group("base.group_system")
        )

    @api.constrains("start_date", "deadline_date")
    def _check_dates(self):
        for rec in self:
            if rec.start_date and rec.deadline_date and rec.deadline_date < rec.start_date:
                raise ValidationError(_("Target selesai (SLA) tidak boleh lebih awal dari tanggal mulai."))

    @api.constrains("contract_value")
    def _check_contract_value(self):
        for rec in self:
            if rec.contract_value < 0.0:
                raise ValidationError(_("Nilai kontrak proyek tidak boleh bernilai negatif."))

    @api.model_create_multi
    def create(self, vals_list):
        if not self._is_project_admin_or_manager():
            raise AccessError(_("Hanya Project Manager atau Admin yang dapat membuat proyek baru."))

        for vals in vals_list:
            if "director_notes" in vals and not self._is_director_or_admin():
                raise AccessError(_("Hanya Direktur yang dapat mengisi catatan arahan direksi."))
            if vals.get("code", _("New")) == _("New"):
                vals["code"] = self.env["ir.sequence"].next_by_code("yorkjaya.project") or _("New")
        return super().create(vals_list)

    def write(self, vals):
        if not self.env.su:
            if "director_notes" in vals and not self._is_director_or_admin():
                raise AccessError(
                    _("Catatan Arahan Direksi hanya dapat diisi atau diubah oleh Direktur.")
                )

            if not self._is_project_admin_or_manager():
                non_director_fields = set(vals.keys()) - {"director_notes"}
                if non_director_fields:
                    raise AccessError(
                        _(
                            "Anda tidak memiliki izin untuk mengubah data proyek/PO. "
                            "Perubahan hanya dapat dilakukan oleh Project Manager."
                        )
                    )

        return super().write(vals)

    def unlink(self):
        if not self._is_project_admin_or_manager():
            raise AccessError(_("Hanya Project Manager atau Admin yang dapat menghapus data proyek."))
        for rec in self:
            if rec.state not in ("draft",):
                raise UserError(
                    _(
                        "Proyek '%(name)s' tidak dapat dihapus karena sudah berjalan (status: %(state)s).",
                        name=rec.name,
                        state=rec.state,
                    )
                )
        return super().unlink()

    def _ymb_sync_operational_state(self):
        """Menyelaraskan status operasional proyek secara otomatis berdasarkan progres task-nya."""
        for rec in self.sudo():
            if rec.state in ("invoiced", "done") or not rec.task_ids:
                continue
            states = set(rec.task_ids.mapped("state"))
            if states <= {"bapp_submitted", "bapp_approved"}:
                target = "bapp_submitted"
            elif states <= {"qc_ready", "approved", "bapp_submitted", "bapp_approved"}:
                target = "qc_review"
            elif states & {"working", "qc_ready", "approved", "bapp_submitted", "bapp_approved"}:
                target = "in_progress"
            else:
                target = rec.state
            if rec.state != target:
                rec.write({"state": target})

    def _transition(self, source, target):
        if not self._is_project_admin_or_manager():
            raise AccessError(_("Hanya Project Manager yang dapat mengubah status proyek secara manual."))
        for rec in self:
            if rec.state == target:
                continue
            if rec.state != source:
                raise UserError(
                    _(
                        "Tidak dapat memindahkan proyek '%(name)s' dari status %(src)s ke %(dst)s.",
                        name=rec.name,
                        src=rec.state,
                        dst=target,
                    )
                )
            rec.write({"state": target})

    def action_start_project(self):
        self._transition("draft", "in_progress")

    def action_submit_qc(self):
        if not self._is_project_admin_or_manager():
            raise AccessError(_("Hanya Project Manager yang dapat mengajukan proyek ke inspeksi QC."))
        for rec in self:
            if rec.state == "draft":
                rec.write({"state": "in_progress"})
        self._transition("in_progress", "qc_review")
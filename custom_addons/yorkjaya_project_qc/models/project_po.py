from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError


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

    @api.constrains("start_date", "deadline_date")
    def _check_dates(self):
        for rec in self:
            if rec.start_date and rec.deadline_date and rec.deadline_date < rec.start_date:
                raise ValidationError(_("Target selesai (SLA) tidak boleh lebih awal dari tanggal mulai."))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("code", _("New")) == _("New"):
                vals["code"] = self.env["ir.sequence"].next_by_code("yorkjaya.project") or _("New")
        return super().create(vals_list)

    def _transition(self, source, target):
        for rec in self:
            if rec.state != source:
                raise UserError(
                    _(
                        "Tidak dapat memindahkan proyek '%(name)s' dari status %(src)s ke %(dst)s.",
                        name=rec.name,
                        src=rec.state,
                        dst=target,
                    )
                )
        self.write({"state": target})

    def action_start_project(self):
        self._transition("draft", "in_progress")

    def action_submit_qc(self):
        self._transition("in_progress", "qc_review")
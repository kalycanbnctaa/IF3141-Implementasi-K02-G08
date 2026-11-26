from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class YorkjayaTask(models.Model):
    _name = "yorkjaya.task"
    _description = "Penugasan Pekerjaan Lapangan"
    _inherit = ["mail.thread"]
    _order = "deadline_date asc"

    code = fields.Char(
        string="Kode Tugas",
        required=True,
        copy=False,
        readonly=True,
        default=lambda self: _("New"),
    )
    name = fields.Char(string="Nama Paket Pekerjaan", required=True, tracking=True)
    project_id = fields.Many2one("yorkjaya.project", string="Proyek / PO", required=True, ondelete="cascade")
    supervisor_id = fields.Many2one("res.users", string="Supervisor Lapangan", required=True, tracking=True)
    technician_ids = fields.Many2many("hr.employee", string="Tim Teknisi")
    deadline_date = fields.Date(string="Tenggat Tahap", required=True, tracking=True)
    progress_percent = fields.Float(string="Progres (%)", default=0.0, tracking=True)
    state = fields.Selection(
        [
            ("assigned", "Ditugaskan"),
            ("working", "Sedang Dikerjakan"),
            ("qc_ready", "Siap QC"),
            ("approved", "Lulus QC"),
        ],
        string="Status Tugas",
        default="assigned",
        required=True,
        tracking=True,
    )

    @api.constrains("progress_percent")
    def _check_progress_percent(self):
        for rec in self:
            if rec.progress_percent < 0.0 or rec.progress_percent > 100.0:
                raise ValidationError(_("Persentase progres harus berada di antara 0% sampai 100%."))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("code", _("New")) == _("New"):
                vals["code"] = self.env["ir.sequence"].next_by_code("yorkjaya.task") or _("New")
        return super().create(vals_list)

    def action_start_work(self):
        self.write({"state": "working"})

    def action_ready_qc(self):
        self.write({"state": "qc_ready"})
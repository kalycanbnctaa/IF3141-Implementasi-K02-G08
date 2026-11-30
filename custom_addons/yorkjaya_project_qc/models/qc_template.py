"""F-06 / FR-10 / UC-06: Pengelolaan Master Template Checklist QC per Jenis Pekerjaan.

Template disusun Project/Service Manager per jenis pekerjaan (instalasi, insulasi,
maintenance, perbaikan). Butir template disalin menjadi baris ``yorkjaya.qc.result``
pada task (lihat ``qc_result.py``) sebagai acuan pemeriksaan Supervisor.
"""

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


def _work_type_selection(model):
    """Pakai pilihan Jenis Pekerjaan yang sama dengan yorkjaya.project (satu sumber)."""
    return model.env["yorkjaya.project"]._fields["work_type"].selection


class YorkjayaQcTemplate(models.Model):
    _name = "yorkjaya.qc.template"
    _description = "Master Template Checklist QC"
    _inherit = ["mail.thread"]
    _order = "work_type, sequence, id"

    name = fields.Char(string="Nama Template", required=True, tracking=True)
    sequence = fields.Integer(
        string="Urutan",
        default=10,
        help="Jika ada lebih dari satu template aktif untuk jenis pekerjaan yang sama, "
        "template dengan urutan terkecil dipakai sebagai default.",
    )
    work_type = fields.Selection(
        selection=_work_type_selection,
        string="Jenis Pekerjaan",
        required=True,
        tracking=True,
    )
    manager_id = fields.Many2one(
        "res.users",
        string="Penanggung Jawab Standar",
        default=lambda self: self.env.user,
        required=True,
        tracking=True,
    )
    description = fields.Text(string="Keterangan")
    active = fields.Boolean(default=True, tracking=True)
    line_ids = fields.One2many(
        "yorkjaya.qc.template.line",
        "template_id",
        string="Butir Pemeriksaan",
        copy=True,
    )
    item_count = fields.Integer(string="Jumlah Butir", compute="_compute_counts", store=True)
    mandatory_count = fields.Integer(string="Butir Wajib", compute="_compute_counts", store=True)

    @api.depends("line_ids", "line_ids.is_mandatory")
    def _compute_counts(self):
        for template in self:
            template.item_count = len(template.line_ids)
            template.mandatory_count = len(template.line_ids.filtered("is_mandatory"))

    # name & work_type wajib diisi, jadi selalu ada di vals saat create: constraint pasti terpicu
    # walau line_ids tidak dikirim sama sekali (constraint hanya dicek untuk field di vals).
    @api.constrains("line_ids", "name", "work_type")
    def _check_has_lines(self):
        for template in self:
            if not template.line_ids:
                raise ValidationError(
                    _(
                        "Template '%(name)s' wajib memiliki minimal satu butir pemeriksaan.",
                        name=template.name,
                    )
                )

    @api.model
    def _get_default_for_work_type(self, work_type):
        """getByWorkType (MS 4 Tabel 1.37): template aktif default untuk jenis pekerjaan."""
        if not work_type:
            return self.browse()
        return self.search([("work_type", "=", work_type)], order="sequence, id", limit=1)

    def copy(self, default=None):
        default = dict(default or {})
        default.setdefault("name", _("%(name)s (Salinan)", name=self.name))
        return super().copy(default)


class YorkjayaQcTemplateLine(models.Model):
    _name = "yorkjaya.qc.template.line"
    _description = "Butir Pemeriksaan Template QC"
    _order = "template_id, sequence, id"

    template_id = fields.Many2one(
        "yorkjaya.qc.template",
        required=True,
        ondelete="cascade",
        index=True,
    )
    sequence = fields.Integer(string="No.", default=10)
    name = fields.Char(string="Butir Pemeriksaan", required=True)
    pass_criteria = fields.Text(string="Kriteria Lulus", required=True)
    is_mandatory = fields.Boolean(string="Wajib", default=True)

    @api.constrains("name", "pass_criteria")
    def _check_not_blank(self):
        for line in self:
            if not (line.name or "").strip():
                raise ValidationError(_("Nama butir pemeriksaan tidak boleh kosong."))
            if not (line.pass_criteria or "").strip():
                raise ValidationError(
                    _(
                        "Butir '%(item)s' belum memiliki kriteria lulus. "
                        "Setiap butir pemeriksaan wajib memiliki kriteria lulus.",
                        item=line.name,
                    )
                )

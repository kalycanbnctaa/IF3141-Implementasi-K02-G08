from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import format_datetime, plaintext2html


class YorkjayaDirectorNoteWizard(models.TransientModel):
    _name = "yorkjaya.director.note.wizard"
    _description = "Wizard Arahan Direktur"

    project_id = fields.Many2one(
        "yorkjaya.project",
        string="Proyek",
        required=True,
        ondelete="cascade",
        default=lambda self: self._default_project_id(),
    )
    note = fields.Text(string="Arahan", required=True)
    assigned_user_id = fields.Many2one(
        "res.users",
        string="Ditujukan Kepada",
        required=True,
        compute="_compute_assigned_user_id",
        store=True,
        precompute=True,
        readonly=False,
        help="Manager yang menerima arahan. Default: Project Manager proyek.",
    )
    date_due = fields.Date(string="Tenggat Tindak Lanjut")

    @api.model
    def _default_project_id(self):
        if self.env.context.get("active_model") == "yorkjaya.project":
            return self.env.context.get("active_id")
        return False

    @api.depends("project_id")
    def _compute_assigned_user_id(self):
        for wizard in self:
            wizard.assigned_user_id = wizard.project_id.manager_id

    def action_confirm(self):
        self.ensure_one()
        note = (self.note or "").strip()
        if not note:
            raise UserError(_("Arahan Direktur wajib diisi sebelum disimpan."))

        project = self.project_id
        header = _(
            "%(date)s - %(author)s:",
            date=format_datetime(self.env, fields.Datetime.now(), dt_format="dd/MM/yyyy HH:mm"),
            author=self.env.user.name,
        )
        entry = f"{header}\n{note}"
        history = f"{entry}\n\n{project.director_notes}" if project.director_notes else entry
        project.write({"director_notes": history})

        body_html = plaintext2html(note)
        project.message_post(
            body=Markup("<p><b>%s</b></p>%s") % (_("Arahan Direktur"), body_html),
            subtype_xmlid="mail.mt_note",
        )
        project.activity_schedule(
            "mail.mail_activity_data_todo",
            date_deadline=self.date_due or fields.Date.context_today(self),
            summary=_("Arahan Direktur"),
            note=body_html,
            user_id=self.assigned_user_id.id,
        )
        return {"type": "ir.actions.act_window_close"}

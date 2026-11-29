"""F-11 / FR-07 / UC-11: Penyiapan Draft Invoice Otomatis dan Penerbitan Invoice Final."""

from datetime import timedelta

from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError


class YorkjayaProjectInvoiceExt(models.Model):
    _name = "yorkjaya.project"
    _inherit = ["yorkjaya.project"]

    bapp_ids = fields.One2many(
        "yorkjaya.bapp",
        "project_id",
        string="Daftar BAPP",
    )
    bapp_revision_ids = fields.One2many(
        "yorkjaya.bapp.revision",
        "project_id",
        string="Riwayat Revisi BAPP",
    )
    invoice_ids = fields.One2many(
        "yorkjaya.invoice",
        "project_id",
        string="Daftar Invoice",
    )
    invoice_count = fields.Integer(
        string="Jumlah Invoice",
        compute="_compute_invoice_count",
    )

    def _compute_invoice_count(self):
        invoice_model = self.env["yorkjaya.invoice"].sudo()
        for project in self:
            project.invoice_count = invoice_model.search_count(
                [("project_id", "=", project.id), ("state", "!=", "cancelled")]
            )

    def action_view_invoices(self):
        self.ensure_one()
        return {
            "name": _("Invoice Proyek"),
            "type": "ir.actions.act_window",
            "res_model": "yorkjaya.invoice",
            "view_mode": "tree,form",
            "domain": [("project_id", "=", self.id)],
            "context": {"default_project_id": self.id},
        }


class YorkjayaInvoice(models.Model):
    _name = "yorkjaya.invoice"
    _description = "Invoice Penagihan Proyek PT Yorkjaya"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "create_date desc, id desc"

    name = fields.Char(
        string="Nomor Invoice",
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
        ondelete="restrict",
        tracking=True,
    )
    bapp_id = fields.Many2one(
        "yorkjaya.bapp",
        string="Referensi BAPP Disetujui",
        required=True,
        ondelete="restrict",
        tracking=True,
    )
    po_number = fields.Char(
        string="Nomor PO Klien",
        related="project_id.po_number",
        store=True,
        readonly=True,
    )
    client_name = fields.Char(
        string="Nama Pelanggan",
        related="project_id.client_name",
        store=True,
        readonly=True,
    )
    client_address = fields.Text(
        string="Alamat Penagihan Pelanggan",
    )
    invoice_date = fields.Date(
        string="Tanggal Invoice",
        required=True,
        default=fields.Date.context_today,
        tracking=True,
    )
    due_date = fields.Date(
        string="Tanggal Jatuh Tempo",
        required=True,
        default=lambda self: fields.Date.context_today(self) + timedelta(days=30),
        tracking=True,
    )
    confirmed_by_id = fields.Many2one(
        "res.users",
        string="Dikonfirmasi Oleh (F&A)",
        readonly=True,
        tracking=True,
    )
    confirmed_date = fields.Date(
        string="Tanggal Terbit Final",
        readonly=True,
        tracking=True,
    )
    payment_date = fields.Date(
        string="Tanggal Pembayaran",
        tracking=True,
    )
    payment_reference = fields.Char(
        string="Referensi / Bukti Pembayaran",
        tracking=True,
    )
    tax_percent = fields.Float(
        string="PPN (%)",
        default=11.0,
        tracking=True,
    )
    line_ids = fields.One2many(
        "yorkjaya.invoice.line",
        "invoice_id",
        string="Rincian Tagihan",
        copy=True,
    )
    amount_untaxed = fields.Float(
        string="Subtotal (DPP)",
        compute="_compute_amounts",
        store=True,
    )
    amount_tax = fields.Float(
        string="Nilai PPN",
        compute="_compute_amounts",
        store=True,
    )
    amount_total = fields.Float(
        string="Total Tagihan (Rp)",
        compute="_compute_amounts",
        store=True,
        tracking=True,
    )
    notes = fields.Text(
        string="Catatan & Instruksi Pembayaran",
        default=lambda self: _(
            "Pembayaran ditransfer ke rekening resmi PT Yorkjaya Maju Bersama "
            "dengan mencantumkan Nomor Invoice dan Nomor PO."
        ),
    )
    state = fields.Selection(
        [
            ("draft", "Draft Invoice"),
            ("posted", "Invoice Final"),
            ("paid", "Lunas"),
            ("cancelled", "Dibatalkan"),
        ],
        string="Status Penagihan",
        default="draft",
        required=True,
        tracking=True,
    )
    payment_status = fields.Selection(
        [
            ("unpaid", "Belum Dibayar"),
            ("paid", "Sudah Dibayar"),
        ],
        string="Status Pembayaran",
        compute="_compute_payment_status",
        store=True,
    )

    @api.depends("line_ids.subtotal", "tax_percent")
    def _compute_amounts(self):
        for inv in self:
            untaxed = sum(inv.line_ids.mapped("subtotal"))
            tax = round(untaxed * (inv.tax_percent or 0.0) / 100.0, 2)
            inv.amount_untaxed = untaxed
            inv.amount_tax = tax
            inv.amount_total = untaxed + tax

    @api.depends("state")
    def _compute_payment_status(self):
        for inv in self:
            inv.payment_status = "paid" if inv.state == "paid" else "unpaid"

    @api.constrains("invoice_date", "due_date")
    def _check_dates(self):
        for inv in self:
            if inv.invoice_date and inv.due_date and inv.due_date < inv.invoice_date:
                raise ValidationError(
                    _("Tanggal jatuh tempo tidak boleh lebih awal dari tanggal invoice.")
                )

    @api.constrains("tax_percent")
    def _check_tax_percent(self):
        for inv in self:
            if inv.tax_percent < 0.0 or inv.tax_percent > 100.0:
                raise ValidationError(_("Persentase PPN harus berada di antara 0% sampai 100%."))

    @api.constrains("bapp_id")
    def _check_bapp_approved(self):
        for inv in self:
            if inv.bapp_id and inv.bapp_id.acceptance_status != "approved":
                raise ValidationError(
                    _(
                        "Invoice hanya dapat dibuat untuk dokumen BAPP yang telah berstatus Disetujui (BAPP saat ini: %(status)s).",
                        status=inv.bapp_id.acceptance_status,
                    )
                )

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", _("New")) == _("New"):
                vals["name"] = self.env["ir.sequence"].next_by_code("yorkjaya.invoice") or _("New")
            if vals.get("bapp_id") and not vals.get("project_id"):
                bapp = self.env["yorkjaya.bapp"].browse(vals["bapp_id"])
                vals["project_id"] = bapp.project_id.id
        return super().create(vals_list)

    def unlink(self):
        for inv in self:
            if inv.state in ("posted", "paid"):
                raise UserError(
                    _(
                        "Invoice Final atau Lunas ('%(name)s') tidak dapat dihapus demi menjaga jejak audit keuangan.",
                        name=inv.name,
                    )
                )
        return super().unlink()

    def _check_finance_permission(self):
        if (
            not self.env.is_superuser()
            and not self.env.user.has_group("yorkjaya_project_qc.group_yorkjaya_finance")
            and not self.env.user.has_group("base.group_system")
        ):
            raise AccessError(
                _("Hanya staf Finance & Accounting yang berwenang menerbitkan Invoice Final atau mencatat pelunasan.")
            )

    @api.model
    def create_draft_from_bapp(self, bapp):
        """FR-07 / UC-11: Membentuk Draft Invoice otomatis secara idempoten saat BAPP disetujui."""
        bapp.ensure_one()
        sudo_self = self.sudo()
        if bapp.acceptance_status != "approved":
            raise UserError(
                _(
                    "Draft Invoice otomatis hanya dapat dibentuk setelah BAPP '%(bapp)s' disetujui pelanggan.",
                    bapp=bapp.name,
                )
            )

        existing = sudo_self.search(
            [("bapp_id", "=", bapp.id), ("state", "!=", "cancelled")],
            limit=1,
        )
        if existing:
            return existing

        project = bapp.project_id
        previous_billed = sum(
            sudo_self.search([("project_id", "=", project.id), ("state", "!=", "cancelled")]).mapped(
                "amount_untaxed"
            )
        )
        contract_val = project.contract_value or 0.0
        default_amount = max(contract_val - previous_billed, 0.0) if contract_val > 0 else 0.0

        today = fields.Date.context_today(sudo_self)
        line_desc = _(
            "Penyelesaian pekerjaan '%(task)s' sesuai BAPP %(bapp)s (PO: %(po)s)",
            task=bapp.task_id.name,
            bapp=bapp.name,
            po=project.po_number or "-",
        )
        invoice = sudo_self.create(
            {
                "project_id": project.id,
                "bapp_id": bapp.id,
                "invoice_date": today,
                "due_date": today + timedelta(days=30),
                "line_ids": [
                    (
                        0,
                        0,
                        {
                            "sequence": 10,
                            "description": line_desc,
                            "quantity": 1.0,
                            "uom_name": "Paket",
                            "unit_price": default_amount,
                        },
                    )
                ],
            }
        )

        finance_group = self.env.ref("yorkjaya_project_qc.group_yorkjaya_finance", raise_if_not_found=False)
        recipients = (
            finance_group.users.filtered(lambda u: u.active and u != self.env.ref("base.user_root"))
            if finance_group
            else self.env["res.users"]
        )
        if not recipients and project.manager_id:
            recipients = project.manager_id

        summary = _("Draft Invoice siap diperiksa & dikonfirmasi")
        note = _(
            "BAPP %(bapp)s untuk proyek %(project)s (PO: %(po)s) telah disetujui pelanggan. "
            "Silakan periksa rincian Draft Invoice %(inv)s dan terbitkan Invoice Final.",
            bapp=bapp.name,
            project=project.name,
            po=project.po_number or "-",
            inv=invoice.name,
        )
        for user in recipients:
            invoice.activity_schedule(
                "mail.mail_activity_data_todo",
                date_deadline=today,
                summary=summary,
                note=note,
                user_id=user.id,
            )

        invoice.message_post(
            body=Markup("<p>%s</p>")
            % _(
                "Draft Invoice %(inv)s terbentuk otomatis dari persetujuan BAPP %(bapp)s.",
                inv=invoice.name,
                bapp=bapp.name,
            )
        )
        return invoice

    def action_confirm_invoice(self):
        """UC-11: Finance & Accounting memvalidasi Draft Invoice menjadi Invoice Final (draft -> posted)."""
        self._check_finance_permission()
        for inv in self:
            if inv.state != "draft":
                raise UserError(
                    _(
                        "Hanya Draft Invoice yang dapat dikonfirmasi menjadi Invoice Final (status saat ini: %(state)s).",
                        state=inv.state,
                    )
                )
            if inv.bapp_id.acceptance_status != "approved":
                raise UserError(_("BAPP referensi belum berstatus Disetujui."))
            if not inv.line_ids or inv.amount_total <= 0.0:
                raise ValidationError(
                    _("Invoice Final wajib memiliki rincian tagihan dengan total nilai lebih besar dari Rp 0.")
                )

            today = fields.Date.context_today(inv)
            inv.write(
                {
                    "state": "posted",
                    "confirmed_by_id": self.env.user.id,
                    "confirmed_date": today,
                }
            )
            inv.activity_feedback(["mail.mail_activity_data_todo"])
            if "invoiced" in dict(inv.project_id._fields["state"].selection):
                inv.project_id.sudo().write({"state": "invoiced"})
            inv.message_post(
                body=Markup("<p>%s</p>")
                % _(
                    "Invoice Final %(inv)s telah dikonfirmasi dan diterbitkan oleh %(user)s pada %(date)s.",
                    inv=inv.name,
                    user=self.env.user.name,
                    date=fields.Date.to_string(today),
                )
            )
        return True

    def action_mark_paid(self):
        """UC-11: Finance & Accounting mencatat pelunasan Invoice Final (posted -> paid)."""
        self._check_finance_permission()
        for inv in self:
            if inv.state != "posted":
                raise UserError(
                    _("Pelunasan hanya dapat dicatat untuk Invoice berstatus Invoice Final.")
                )
            pay_date = inv.payment_date or fields.Date.context_today(inv)
            inv.write(
                {
                    "state": "paid",
                    "payment_date": pay_date,
                }
            )
            if "done" in dict(inv.project_id._fields["state"].selection):
                inv.project_id.sudo().write({"state": "done"})
            inv.message_post(
                body=Markup("<p>%s</p>")
                % _(
                    "Pembayaran untuk Invoice %(inv)s telah diterima LUNAS pada %(date)s (Ref: %(ref)s).",
                    inv=inv.name,
                    date=fields.Date.to_string(pay_date),
                    ref=inv.payment_reference or "-",
                )
            )
        return True

    def action_cancel_invoice(self):
        self._check_finance_permission()
        for inv in self:
            if inv.state != "draft":
                raise UserError(
                    _("Hanya Draft Invoice yang belum diterbitkan yang dapat dibatalkan.")
                )
            inv.write({"state": "cancelled"})
        return True

    def action_reset_to_draft(self):
        self._check_finance_permission()
        for inv in self:
            if inv.state != "cancelled":
                raise UserError(_("Hanya Invoice berstatus Dibatalkan yang dapat dikembalikan ke Draft."))
            inv.write({"state": "draft"})
        return True

    def action_print_invoice_pdf(self):
        """Mencetak dokumen resmi Invoice Final dalam format QWeb PDF."""
        self.ensure_one()
        if self.state not in ("posted", "paid"):
            raise UserError(
                _("Cetakan PDF Invoice resmi hanya tersedia setelah Invoice dikonfirmasi menjadi Invoice Final.")
            )
        return self.env.ref("yorkjaya_project_qc.action_report_yorkjaya_invoice").report_action(self)


class YorkjayaInvoiceLine(models.Model):
    _name = "yorkjaya.invoice.line"
    _description = "Rincian Baris Invoice PT Yorkjaya"
    _order = "sequence, id"

    invoice_id = fields.Many2one(
        "yorkjaya.invoice",
        string="Invoice",
        required=True,
        ondelete="cascade",
    )
    sequence = fields.Integer(
        string="No.",
        default=10,
    )
    description = fields.Char(
        string="Uraian Pekerjaan / Termin",
        required=True,
    )
    quantity = fields.Float(
        string="Kuantitas",
        default=1.0,
        required=True,
    )
    uom_name = fields.Char(
        string="Satuan",
        default="Paket",
    )
    unit_price = fields.Float(
        string="Harga Satuan (Rp)",
        required=True,
        default=0.0,
    )
    subtotal = fields.Float(
        string="Jumlah (Rp)",
        compute="_compute_subtotal",
        store=True,
    )

    @api.depends("quantity", "unit_price")
    def _compute_subtotal(self):
        for line in self:
            line.subtotal = round((line.quantity or 0.0) * (line.unit_price or 0.0), 2)

    @api.constrains("quantity", "unit_price")
    def _check_line_values(self):
        for line in self:
            if line.quantity <= 0.0:
                raise ValidationError(_("Kuantitas pada rincian invoice harus lebih besar dari 0."))
            if line.unit_price < 0.0:
                raise ValidationError(_("Harga satuan pada rincian invoice tidak boleh bernilai negatif."))

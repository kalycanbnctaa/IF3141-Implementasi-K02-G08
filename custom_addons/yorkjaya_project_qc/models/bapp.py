from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError


class YorkjayaTaskStageGate(models.Model):
    _inherit = "yorkjaya.task"

    state = fields.Selection(
        selection_add=[
            ("bapp_submitted", "BAPP Diajukan"),
            ("bapp_approved", "BAPP Disetujui"),
        ],
        ondelete={
            "bapp_submitted": "set default",
            "bapp_approved": "set default",
        },
    )
    bapp_ids = fields.One2many(
        comodel_name="yorkjaya.bapp",
        inverse_name="task_id",
        string="Daftar BAPP",
    )
    latest_bapp_id = fields.Many2one(
        comodel_name="yorkjaya.bapp",
        string="BAPP Terkini",
        compute="_compute_latest_bapp",
        store=True,
    )
    bapp_status = fields.Selection(
        selection=[
            ("none", "Belum Ada BAPP"),
            ("draft", "Draft"),
            ("submitted", "BAPP Diajukan"),
            ("approved", "BAPP Disetujui"),
            ("rejected", "BAPP Ditolak"),
        ],
        string="Status BAPP",
        compute="_compute_latest_bapp",
        store=True,
    )

    @api.depends("bapp_ids", "bapp_ids.acceptance_status", "bapp_ids.revision_count")
    def _compute_latest_bapp(self):
        for task in self:
            if task.bapp_ids:
                latest = task.bapp_ids.sorted(
                    key=lambda r: (r.revision_count, r.id), reverse=True
                )[0]
                task.latest_bapp_id = latest.id
                task.bapp_status = latest.acceptance_status
            else:
                task.latest_bapp_id = False
                task.bapp_status = "none"

    def check_stage_gate_qc(self):
        """FR-09 / UC-08: Validasi Stage Gate QC sebelum pengajuan BAPP.
        Memblokir proses jika ada butir wajib QC yang kosong, gagal, atau belum diverifikasi.
        """
        self.ensure_one()
        if "yorkjaya.qc.result" not in self.env:
            if (
                "progress_percent" in self._fields
                and (self.progress_percent or 0.0) < 100.0
            ):
                raise UserError(
                    _(
                        "Validasi Stage Gate Gagal pada task '%(name)s':\n"
                        "Progres pekerjaan fisik harus mencapai 100%% sebelum pengajuan BAPP.",
                        name=self.name,
                    )
                )
            return True

        qc_results = self.env["yorkjaya.qc.result"].search(
            [
                ("task_id", "=", self.id),
            ]
        )
        if not qc_results:
            raise UserError(
                _(
                    "Validasi Stage Gate QC Gagal pada task '%(name)s':\n"
                    "Belum ada daftar pemeriksaan Quality Control (QC) yang terpasang pada task ini.",
                    name=self.name,
                )
            )
        mandatory_items = qc_results.filtered(lambda r: r.is_mandatory)
        if not mandatory_items:
            raise UserError(
                _(
                    "Validasi Stage Gate QC Gagal pada task '%(name)s':\n"
                    "Tidak ditemukan butir pemeriksaan wajib pada checklist QC.",
                    name=self.name,
                )
            )
        failed_reasons = []
        for item in mandatory_items:
            item_label = item.item_name or _("Butir QC #%(id)s", id=item.id)
            if not item.result_status or item.result_status == "pending":
                failed_reasons.append(
                    _("- %(item)s: Belum diisi / masih pending", item=item_label)
                )
            elif item.result_status == "fail":
                failed_reasons.append(
                    _("- %(item)s: Status GAGAL (Perlu Perbaikan)", item=item_label)
                )
            elif item.result_status != "pass":
                failed_reasons.append(
                    _("- %(item)s: Status tidak valid", item=item_label)
                )
            if not item.is_verified:
                failed_reasons.append(
                    _(
                        "- %(item)s: Belum ditandai Terverifikasi oleh Supervisor",
                        item=item_label,
                    )
                )
        if failed_reasons:
            raise UserError(
                _(
                    "STAGE GATE QC TERKUNCI!\n"
                    "Task '%(name)s' tidak dapat diajukan BAPP karena persyaratan QC belum terpenuhi 100%%:\n\n%(reasons)s",
                    name=self.name,
                    reasons="\n".join(failed_reasons),
                )
            )
        return True

    def write(self, vals):
        """Mencegah perpindahan field state ke 'bapp_submitted' / 'bapp_approved' secara langsung
        jika Stage Gate QC belum lulus 100% (FR-09 / QR-1).
        """
        target_state = vals.get("state")
        if target_state in ("bapp_submitted", "bapp_approved"):
            for task in self:
                task.check_stage_gate_qc()
                if target_state == "bapp_approved":
                    approved_bapp = task.bapp_ids.filtered(
                        lambda b: b.acceptance_status == "approved"
                    )
                    if not approved_bapp:
                        raise UserError(
                            _(
                                "Task '%(name)s' tidak dapat dipindahkan ke status 'BAPP Disetujui' "
                                "sebelum dokumen BAPP bertanda tangan dicatat Disetujui.",
                                name=task.name,
                            )
                        )
        return super().write(vals)

    def action_open_or_generate_bapp(self):
        """UC-09: Memvalidasi Stage Gate QC dan membuat dokumen BAPP Digital."""
        self.ensure_one()
        self.check_stage_gate_qc()
        existing_active = self.bapp_ids.filtered(
            lambda b: b.acceptance_status in ("draft", "submitted", "approved")
        )
        if existing_active:
            target_bapp = existing_active[0]
        else:
            rev_num = len(self.bapp_ids) + 1
            target_bapp = self.env["yorkjaya.bapp"].create(
                {
                    "task_id": self.id,
                    "project_id": self.project_id.id,
                    "revision_count": rev_num,
                }
            )
            target_bapp._populate_bapp_snapshot()
        return {
            "name": _("Dokumen BAPP Digital"),
            "type": "ir.actions.act_window",
            "res_model": "yorkjaya.bapp",
            "view_mode": "form",
            "res_id": target_bapp.id,
            "target": "current",
        }


class YorkjayaBapp(models.Model):
    _name = "yorkjaya.bapp"
    _description = "Berita Acara Penyelesaian Pekerjaan (BAPP)"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "create_date desc, id desc"

    name = fields.Char(
        string="Nomor Dokumen BAPP",
        required=True,
        copy=False,
        readonly=True,
        default=lambda self: _("New"),
        tracking=True,
    )
    project_id = fields.Many2one(
        comodel_name="yorkjaya.project",
        string="Proyek",
        required=True,
        ondelete="cascade",
        tracking=True,
    )
    task_id = fields.Many2one(
        comodel_name="yorkjaya.task",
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
    work_location = fields.Char(
        string="Lokasi Pekerjaan",
        compute="_compute_project_info",
        store=True,
    )
    supervisor_id = fields.Many2one(
        comodel_name="res.users",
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
        selection=[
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
    # Respons Pelanggan (UC-09 / L-18)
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
    # Lampiran Hasil QC
    qc_line_ids = fields.One2many(
        comodel_name="yorkjaya.bapp.qc.line",
        inverse_name="bapp_id",
        string="Lampiran Hasil Pemeriksaan QC",
    )

    @api.depends("project_id")
    def _compute_project_info(self):
        """Mengambil atribut proyek secara dinamis dari yorkjaya.project tanpa KeyError."""
        for rec in self:
            proj = rec.project_id
            if not proj:
                rec.customer_name = False
                rec.po_number = False
                rec.work_location = False
                continue

            if "client_name" in proj._fields and proj.client_name:
                rec.customer_name = proj.client_name
            elif "customer_id" in proj._fields and proj.customer_id:
                rec.customer_name = proj.customer_id.name
            elif "partner_id" in proj._fields and proj.partner_id:
                rec.customer_name = proj.partner_id.name
            elif "customer_name" in proj._fields and proj.customer_name:
                rec.customer_name = proj.customer_name
            else:
                rec.customer_name = "-"

            if "po_number" in proj._fields and proj.po_number:
                rec.po_number = proj.po_number
            elif "po_id" in proj._fields and proj.po_id:
                rec.po_number = proj.po_id.po_number
            elif "po_ids" in proj._fields and proj.po_ids:
                rec.po_number = proj.po_ids[0].po_number
            else:
                rec.po_number = "-"

            if "location" in proj._fields and proj.location:
                rec.work_location = proj.location
            elif "work_location" in proj._fields and proj.work_location:
                rec.work_location = proj.work_location
            else:
                rec.work_location = "-"

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", _("New")) == _("New"):
                vals["name"] = (
                    self.env["ir.sequence"].next_by_code("yorkjaya.bapp") or _("New")
                )
        return super().create(vals_list)

    def _populate_bapp_snapshot(self):
        """Mengambil snapshot hasil checklist QC lulus dari yorkjaya.task (UC-09)."""
        self.ensure_one()
        self.qc_line_ids.unlink()
        if "yorkjaya.qc.result" in self.env:
            qc_results = self.env["yorkjaya.qc.result"].search(
                [
                    ("task_id", "=", self.task_id.id),
                ]
            )
            line_vals = []
            for idx, res in enumerate(qc_results, start=1):
                line_vals.append(
                    {
                        "bapp_id": self.id,
                        "sequence": idx,
                        "item_name": res.item_name,
                        "acceptance_criteria": res.acceptance_criteria,
                        "source_type": getattr(res, "source_type", "internal")
                        or "internal",
                        "result_status": res.result_status,
                        "inspection_notes": res.inspection_notes,
                        "qc_photo_file": getattr(res, "qc_photo_file", False),
                    }
                )
            if line_vals:
                self.env["yorkjaya.bapp.qc.line"].create(line_vals)
        self.work_summary = _(
            "Pekerjaan '%(task)s' pada proyek '%(project)s' (Nomor PO: %(po)s) telah selesai dilaksanakan "
            "dan lulus seluruh pemeriksaan Quality Control internal.",
            task=self.task_id.name,
            project=self.project_id.name,
            po=self.po_number or "-",
        )

    def action_refresh_snapshot(self):
        """Memperbarui ulang lampiran hasil QC pada draft BAPP."""
        for rec in self:
            if rec.acceptance_status != "draft":
                raise UserError(
                    _("Lampiran BAPP hanya dapat diperbarui saat status masih Draft.")
                )
            rec.task_id.check_stage_gate_qc()
            rec._populate_bapp_snapshot()

    def action_submit_to_customer(self):
        """UC-09 Langkah 5-6: Mengajukan BAPP ke pelanggan setelah lolos Stage Gate QC."""
        for rec in self:
            rec.task_id.check_stage_gate_qc()
            if not rec.qc_line_ids:
                rec._populate_bapp_snapshot()
            rec.write(
                {
                    "acceptance_status": "submitted",
                    "submission_date": fields.Date.context_today(rec),
                }
            )
            if "state" in rec.task_id._fields:
                rec.task_id.write({"state": "bapp_submitted"})
            rec.message_post(
                body=_(
                    "Dokumen BAPP <b>%(name)s</b> telah diajukan kepada pelanggan pada tanggal %(date)s.",
                    name=rec.name,
                    date=rec.submission_date,
                )
            )

    def action_record_approved(self):
        """UC-09 Langkah 8-9: Mencatat persetujuan pelanggan + unggah file BAPP TTD,
        mengubah state task ke 'bapp_approved', dan memicu auto-generate Draft Invoice (FR-07).
        """
        for rec in self:
            if rec.acceptance_status != "submitted":
                raise UserError(
                    _(
                        "Persetujuan hanya dapat dicatat untuk BAPP berstatus Diajukan ke Pelanggan."
                    )
                )
            if not rec.customer_representative:
                raise ValidationError(
                    _(
                        "Nama Perwakilan Pelanggan wajib diisi sebelum mencatat persetujuan BAPP."
                    )
                )
            if not rec.signed_bapp_file:
                raise ValidationError(
                    _(
                        "Berkas BAPP yang telah ditandatangani pelanggan wajib diunggah terlebih dahulu."
                    )
                )
            resp_date = rec.customer_response_date or fields.Date.context_today(rec)
            rec.write(
                {
                    "acceptance_status": "approved",
                    "customer_response_date": resp_date,
                }
            )
            if "state" in rec.task_id._fields:
                rec.task_id.write({"state": "bapp_approved"})
            # Integrasi otomatis ke Orang 5 (yorkjaya.invoice) jika model sudah di-merge
            if "yorkjaya.invoice" in self.env:
                invoice_model = self.env["yorkjaya.invoice"]
                if hasattr(invoice_model, "create_draft_from_bapp"):
                    invoice_model.create_draft_from_bapp(rec)
            rec.message_post(
                body=_(
                    "BAPP <b>%(name)s</b> telah <b>DISETUJUI</b> oleh perwakilan pelanggan (%(rep)s) pada %(date)s.",
                    name=rec.name,
                    rep=rec.customer_representative,
                    date=resp_date,
                )
            )

    def action_record_rejected(self):
        """UC-09 Alternatif 7a -> UC-10: Mencatat penolakan BAPP oleh pelanggan,
        mengembalikan state task ke 'working' (Sedang Dikerjakan), dan membentuk daftar butir perbaikan.
        """
        for rec in self:
            if rec.acceptance_status != "submitted":
                raise UserError(
                    _(
                        "Penolakan hanya dapat dicatat untuk BAPP berstatus Diajukan ke Pelanggan."
                    )
                )
            if not rec.customer_representative:
                raise ValidationError(
                    _(
                        "Nama Perwakilan Pelanggan wajib diisi sebelum mencatat penolakan BAPP."
                    )
                )
            if not rec.rejection_notes or not rec.rejection_notes.strip():
                raise ValidationError(
                    _(
                        "Catatan penolakan pelanggan wajib diisi (tuliskan satu butir perbaikan per baris)."
                    )
                )
            resp_date = rec.customer_response_date or fields.Date.context_today(rec)
            rec.write(
                {
                    "acceptance_status": "rejected",
                    "customer_response_date": resp_date,
                }
            )
            # Kembalikan task ke tahap Sedang Dikerjakan (working)
            if "state" in rec.task_id._fields:
                rec.task_id.write({"state": "working"})
            # Reset verifikasi QC agar wajib dilakukan QC ulang setelah perbaikan
            if "yorkjaya.qc.result" in self.env:
                qc_items = self.env["yorkjaya.qc.result"].search(
                    [
                        ("task_id", "=", rec.task_id.id),
                    ]
                )
                if qc_items:
                    qc_items.write({"is_verified": False})
            # Integrasi otomatis ke Orang 5 (yorkjaya.bapp.revision) jika model sudah di-merge
            if "yorkjaya.bapp.revision" in self.env:
                lines = [
                    line.strip()
                    for line in rec.rejection_notes.splitlines()
                    if line.strip()
                ]
                for item_desc in lines:
                    self.env["yorkjaya.bapp.revision"].create(
                        {
                            "bapp_id": rec.id,
                            "task_id": rec.task_id.id,
                            "project_id": rec.project_id.id,
                            "item_to_fix": item_desc,
                        }
                    )
            rec.message_post(
                body=_(
                    "BAPP <b>%(name)s</b> <b>DITOLAK</b> oleh pelanggan (%(rep)s) pada %(date)s. "
                    "Task dikembalikan ke tahap Sedang Dikerjakan untuk tindak lanjut perbaikan.",
                    name=rec.name,
                    rep=rec.customer_representative,
                    date=resp_date,
                )
            )

    def action_print_bapp_pdf(self):
        """Mencetak / mengunduh Dokumen BAPP Digital dalam format QWeb PDF (L-17)."""
        self.ensure_one()
        return self.env.ref(
            "yorkjaya_project_qc.action_report_yorkjaya_bapp"
        ).report_action(self)


class YorkjayaBappQcLine(models.Model):
    _name = "yorkjaya.bapp.qc.line"
    _description = "Detail Butir Hasil QC pada Dokumen BAPP"
    _order = "sequence, id"

    bapp_id = fields.Many2one(
        comodel_name="yorkjaya.bapp",
        string="Dokumen BAPP",
        required=True,
        ondelete="cascade",
    )
    sequence = fields.Integer(string="No.", default=1)
    item_name = fields.Char(string="Butir Pemeriksaan", required=True)
    acceptance_criteria = fields.Text(string="Kriteria Kelulusan")
    source_type = fields.Selection(
        selection=[
            ("internal", "Standar Internal"),
            ("po_special", "Kriteria Khusus PO"),
        ],
        string="Sumber Standar",
        default="internal",
    )
    result_status = fields.Selection(
        selection=[
            ("pending", "Belum Diperiksa"),
            ("pass", "Lulus"),
            ("fail", "Gagal"),
        ],
        string="Hasil",
        default="pass",
    )
    inspection_notes = fields.Text(string="Catatan Pemeriksaan")
    qc_photo_file = fields.Binary(string="Foto Bukti QC", attachment=True)
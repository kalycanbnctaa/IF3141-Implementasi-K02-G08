from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

BAPP_SUBMIT_TASK_STATES = ("approved",)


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
            if self.state not in BAPP_SUBMIT_TASK_STATES:
                raise UserError(
                    _(
                        "BAPP baru hanya dapat dibuat saat task berstatus Lolos QC "
                        "(status task '%(name)s' saat ini: %(state)s).",
                        name=self.name,
                        state=dict(self._fields["state"].selection).get(
                            self.state, self.state
                        ),
                    )
                )
            rev_num = len(self.bapp_ids) + 1
            target_bapp = self.env["yorkjaya.bapp"].create(
                {
                    "task_id": self.id,
                    "project_id": self.project_id.id,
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
    qc_line_ids = fields.One2many(
        comodel_name="yorkjaya.bapp.qc.line",
        inverse_name="bapp_id",
        string="Lampiran Hasil Pemeriksaan QC",
    )

    @api.depends("project_id.client_name", "project_id.po_number", "project_id.site_location")
    def _compute_project_info(self):
        for rec in self:
            proj = rec.project_id
            rec.customer_name = proj.client_name or "-"
            rec.po_number = proj.po_number or "-"
            rec.work_location = proj.site_location or "-"

    def _is_manager_or_admin(self):
        return (
            self.env.su
            or self.env.user.has_group("yorkjaya_project_qc.group_yorkjaya_manager")
            or self.env.user.has_group("base.group_system")
        )

    def _check_bapp_operator_permission(self):
        """Memastikan user berwenang atas BAPP ini: Project Manager / Admin,
        atau Supervisor yang ditugaskan pada task terkait.
        """
        if self._is_manager_or_admin():
            return
        for rec in self:
            if rec.task_id.supervisor_id != self.env.user:
                raise AccessError(
                    _(
                        "Akses ditolak: Anda hanya dapat memproses BAPP untuk task yang ditugaskan kepada Anda ('%(task)s').",
                        task=rec.task_id.name,
                    )
                )

    @api.model_create_multi
    def create(self, vals_list):
        is_mgr = self._is_manager_or_admin()
        for vals in vals_list:
            if vals.get("acceptance_status") and vals["acceptance_status"] != "draft":
                raise UserError(
                    _("Dokumen BAPP baru harus dibuat dalam status Draft terlebih dahulu.")
                )
            task_id = vals.get("task_id")
            if task_id:
                task = self.env["yorkjaya.task"].browse(task_id)
                if task.exists():
                    if not is_mgr and task.supervisor_id != self.env.user:
                        raise AccessError(
                            _(
                                "Akses ditolak: Anda hanya dapat membuat BAPP untuk task yang ditugaskan kepada Anda ('%(task)s').",
                                task=task.name,
                            )
                        )
                    if task.state not in BAPP_SUBMIT_TASK_STATES:
                        raise UserError(
                            _(
                                "BAPP hanya dapat dibuat untuk task berstatus Lolos QC "
                                "(status task '%(name)s' saat ini: %(state)s).",
                                name=task.name,
                                state=dict(task._fields["state"].selection).get(
                                    task.state, task.state
                                ),
                            )
                        )
                    task.check_stage_gate_qc()
                    if not vals.get("project_id") and task.project_id:
                        vals["project_id"] = task.project_id.id
            if vals.get("name", _("New")) == _("New"):
                vals["name"] = (
                    self.env["ir.sequence"].next_by_code("yorkjaya.bapp") or _("New")
                )
        records = super().create(vals_list)
        for rec in records:
            if not rec.qc_line_ids:
                rec._populate_bapp_snapshot()
        return records

    def write(self, vals):
        if "acceptance_status" in vals and not self.env.su:
            raise UserError(
                _(
                    "Status BAPP tidak dapat diubah secara langsung. "
                    "Gunakan tombol Ajukan BAPP, Catat Persetujuan, atau Catat Penolakan."
                )
            )
        if ("task_id" in vals or "project_id" in vals) and any(
            rec.acceptance_status != "draft" for rec in self
        ):
            raise UserError(
                _("Task atau Proyek pada dokumen BAPP yang sudah diajukan tidak dapat diubah.")
            )
        return super().write(vals)

    def _populate_bapp_snapshot(self):
        """Mengambil snapshot hasil checklist QC dari yorkjaya.qc.result (UC-09).
        Dijalankan dengan sudo karena Supervisor tidak memiliki hak ubah pada lampiran QC.
        """
        self.ensure_one()
        sudo_self = self.sudo()
        sudo_self.qc_line_ids.unlink()
        qc_results = sudo_self.env["yorkjaya.qc.result"].search(
            [("task_id", "=", self.task_id.id)]
        )
        line_vals = [
            {
                "bapp_id": self.id,
                "sequence": idx,
                "item_name": res.item_name,
                "acceptance_criteria": res.acceptance_criteria,
                "source_type": res.source_type or "internal",
                "result_status": res.result_status,
                "inspection_notes": res.inspection_notes,
                "qc_photo_file": res.qc_photo_file,
            }
            for idx, res in enumerate(qc_results, start=1)
        ]
        if line_vals:
            sudo_self.env["yorkjaya.bapp.qc.line"].create(line_vals)
        sudo_self.work_summary = _(
            "Pekerjaan '%(task)s' pada proyek '%(project)s' (Nomor PO: %(po)s) telah selesai dilaksanakan "
            "dan lulus seluruh pemeriksaan Quality Control internal.",
            task=self.task_id.name,
            project=self.project_id.name,
            po=self.po_number or "-",
        )

    def action_refresh_snapshot(self):
        """Memperbarui ulang lampiran hasil QC pada draft BAPP."""
        self._check_bapp_operator_permission()
        for rec in self:
            if rec.acceptance_status != "draft":
                raise UserError(
                    _("Lampiran BAPP hanya dapat diperbarui saat status masih Draft.")
                )
            rec.task_id.check_stage_gate_qc()
            rec._populate_bapp_snapshot()

    def action_submit_to_customer(self):
        """UC-09 Langkah 5-6: Mengajukan BAPP ke pelanggan setelah lolos Stage Gate QC."""
        self._check_bapp_operator_permission()
        for rec in self:
            if rec.acceptance_status != "draft":
                raise UserError(
                    _(
                        "Hanya BAPP berstatus Draft yang dapat diajukan ke pelanggan "
                        "(status BAPP '%(name)s' saat ini: %(status)s).",
                        name=rec.name,
                        status=dict(rec._fields["acceptance_status"].selection).get(
                            rec.acceptance_status, rec.acceptance_status
                        ),
                    )
                )
            if rec.task_id.state not in BAPP_SUBMIT_TASK_STATES:
                raise UserError(
                    _(
                        "BAPP hanya dapat diajukan dari task berstatus Lolos QC "
                        "(status task '%(name)s' saat ini: %(state)s).",
                        name=rec.task_id.name,
                        state=dict(rec.task_id._fields["state"].selection).get(
                            rec.task_id.state, rec.task_id.state
                        ),
                    )
                )
            rec.task_id.check_stage_gate_qc()
            rec._populate_bapp_snapshot()
            rec.sudo().write(
                {
                    "acceptance_status": "submitted",
                    "submission_date": fields.Date.context_today(rec),
                }
            )
            rec.task_id.sudo().write({"state": "bapp_submitted"})
            rec.project_id._ymb_sync_operational_state()
            rec.message_post(
                body=Markup("<p>%s</p>")
                % _(
                    "Dokumen BAPP %(name)s telah diajukan kepada pelanggan pada tanggal %(date)s.",
                    name=rec.name,
                    date=fields.Date.to_string(rec.submission_date),
                )
            )

    def action_record_approved(self):
        """UC-09 Langkah 8-9: Mencatat persetujuan pelanggan + unggah file BAPP TTD,
        mengubah state task ke 'bapp_approved', dan memicu auto-generate Draft Invoice (FR-07).
        """
        self._check_bapp_operator_permission()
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
            rec.sudo().write(
                {
                    "acceptance_status": "approved",
                    "customer_response_date": resp_date,
                }
            )
            rec.task_id.sudo().write({"state": "bapp_approved"})
            rec.project_id._ymb_sync_operational_state()
            self.env["yorkjaya.invoice"].create_draft_from_bapp(rec)
            rec.message_post(
                body=Markup("<p>%s</p>")
                % _(
                    "BAPP %(name)s telah DISETUJUI oleh perwakilan pelanggan (%(rep)s) pada %(date)s.",
                    name=rec.name,
                    rep=rec.customer_representative,
                    date=fields.Date.to_string(resp_date),
                )
            )

    def _validate_rejection_inputs(self):
        self.ensure_one()
        self._check_bapp_operator_permission()
        if self.acceptance_status != "submitted":
            raise UserError(
                _(
                    "Penolakan hanya dapat dicatat untuk BAPP berstatus Diajukan ke Pelanggan."
                )
            )
        if not self.customer_representative:
            raise ValidationError(
                _(
                    "Nama Perwakilan Pelanggan wajib diisi sebelum mencatat penolakan BAPP."
                )
            )
        if not self.rejection_notes or not self.rejection_notes.strip():
            raise ValidationError(
                _(
                    "Catatan penolakan pelanggan wajib diisi (tuliskan satu butir perbaikan per baris)."
                )
            )

    def _execute_rejection_state_transition(self):
        """Helper tunggal untuk mengembalikan task, proyek, dan mereset status QC saat BAPP ditolak."""
        self.ensure_one()
        self._check_bapp_operator_permission()
        resp_date = self.customer_response_date or fields.Date.context_today(self)
        self.sudo().write(
            {
                "acceptance_status": "rejected",
                "customer_response_date": resp_date,
            }
        )
        self.task_id.sudo().write({"state": "working"})
        self.project_id._ymb_sync_operational_state()
        qc_items = self.env["yorkjaya.qc.result"].sudo().search(
            [("task_id", "=", self.task_id.id)]
        )
        if qc_items:
            qc_items.write({"is_verified": False, "result_status": "pending"})
        return resp_date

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

    def _check_bapp_snapshot_editable(self):
        if self.env.su:
            return
        for line in self:
            if line.bapp_id.acceptance_status != "draft":
                raise UserError(
                    _(
                        "Lampiran snapshot QC pada BAPP '%(name)s' yang sudah diajukan/disetujui tidak dapat diubah atau dihapus.",
                        name=line.bapp_id.name,
                    )
                )

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            bapp_ids = {vals.get("bapp_id") for vals in vals_list if vals.get("bapp_id")}
            if bapp_ids:
                locked_bapps = (
                    self.env["yorkjaya.bapp"]
                    .browse(list(bapp_ids))
                    .filtered(lambda b: b.acceptance_status != "draft")
                )
                if locked_bapps:
                    raise UserError(
                        _(
                            "Tidak dapat menambahkan lampiran hasil QC ke BAPP '%(name)s' yang sudah bukan Draft.",
                            name=locked_bapps[0].name,
                        )
                    )
        return super().create(vals_list)

    def write(self, vals):
        self._check_bapp_snapshot_editable()
        if not self.env.su and "bapp_id" in vals:
            raise UserError(_("Lampiran hasil QC tidak dapat dipindahkan ke dokumen BAPP lain."))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_locked_bapp(self):
        self._check_bapp_snapshot_editable()
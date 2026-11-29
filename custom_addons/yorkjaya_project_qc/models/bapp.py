from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError


class ProjectTaskStageGate(models.Model):
    _inherit = 'project.task'

    bapp_ids = fields.One2many(
        comodel_name='yorkjaya.bapp',
        inverse_name='task_id',
        string='Daftar BAPP',
    )
    latest_bapp_id = fields.Many2one(
        comodel_name='yorkjaya.bapp',
        string='BAPP Terkini',
        compute='_compute_latest_bapp',
        store=True,
    )
    bapp_status = fields.Selection(
        selection=[
            ('none', 'Belum Ada BAPP'),
            ('draft', 'Draft'),
            ('submitted', 'BAPP Diajukan'),
            ('approved', 'BAPP Disetujui'),
            ('rejected', 'BAPP Ditolak'),
        ],
        string='Status BAPP',
        compute='_compute_latest_bapp',
        store=True,
    )

    @api.depends('bapp_ids', 'bapp_ids.acceptance_status', 'bapp_ids.revision_count')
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
                task.bapp_status = 'none'

    def check_stage_gate_qc(self):
        """FR-09 / UC-08: Validasi Stage Gate QC sebelum pengajuan BAPP.
        Memblokir proses jika ada butir wajib QC yang kosong, gagal, atau belum diverifikasi.
        """
        self.ensure_one()
        qc_results = self.env['yorkjaya.qc.result'].search([
            ('task_id', '=', self.id),
        ])

        if not qc_results:
            raise UserError(_(
                'Validasi Stage Gate QC Gagal pada task "%s":\n'
                'Belum ada daftar pemeriksaan Quality Control (QC) yang terpasang pada task ini.'
            ) % self.name)

        mandatory_items = qc_results.filtered(lambda r: r.is_mandatory)
        if not mandatory_items:
            raise UserError(_(
                'Validasi Stage Gate QC Gagal pada task "%s":\n'
                'Tidak ditemukan butir pemeriksaan wajib pada checklist QC.'
            ) % self.name)

        failed_reasons = []
        for item in mandatory_items:
            item_label = item.item_name or _('Butir QC #%s') % item.id
            if not item.result_status or item.result_status == 'pending':
                failed_reasons.append(_('- %s: Belum diisi / masih pending') % item_label)
            elif item.result_status == 'fail':
                failed_reasons.append(_('- %s: Status GAGAL (Perlu Perbaikan)') % item_label)
            elif item.result_status != 'pass':
                failed_reasons.append(_('- %s: Status tidak valid') % item_label)

            if not item.is_verified:
                failed_reasons.append(_('- %s: Belum ditandai Terverifikasi oleh Supervisor') % item_label)

        if failed_reasons:
            raise UserError(_(
                'STAGE GATE QC TERKUNCI!\n'
                'Task "%s" tidak dapat diajukan BAPP karena persyaratan QC belum terpenuhi 100%%:\n\n%s'
            ) % (self.name, '\n'.join(failed_reasons)))

        return True

    def write(self, vals):
        """Mencegah perpindahan stage Kanban/Dropdown ke 'BAPP Diajukan' secara langsung
        jika Stage Gate QC belum lulus 100% (FR-09 / QR-1).
        """
        if 'stage_id' in vals:
            new_stage = self.env['project.task.type'].browse(vals['stage_id'])
            if new_stage.exists() and new_stage.name in ('BAPP Diajukan', 'BAPP Disetujui'):
                for task in self:
                    task.check_stage_gate_qc()
                    if new_stage.name == 'BAPP Disetujui':
                        approved_bapp = task.bapp_ids.filtered(
                            lambda b: b.acceptance_status == 'approved'
                        )
                        if not approved_bapp:
                            raise UserError(_(
                                'Task "%s" tidak dapat dipindahkan ke tahap "BAPP Disetujui" '
                                'sebelum dokumen BAPP bertanda tangan dicatat Disetujui.'
                            ) % task.name)
        return super().write(vals)

    def action_open_or_generate_bapp(self):
        """UC-09: Memvalidasi Stage Gate QC dan membuat dokumen BAPP Digital."""
        self.ensure_one()
        self.check_stage_gate_qc()

        existing_active = self.bapp_ids.filtered(
            lambda b: b.acceptance_status in ('draft', 'submitted', 'approved')
        )
        if existing_active:
            target_bapp = existing_active[0]
        else:
            rev_num = len(self.bapp_ids) + 1
            target_bapp = self.env['yorkjaya.bapp'].create({
                'task_id': self.id,
                'project_id': self.project_id.id,
                'revision_count': rev_num,
            })
            target_bapp._populate_bapp_snapshot()

        return {
            'name': _('Dokumen BAPP Digital'),
            'type': 'ir.actions.act_window',
            'res_model': 'yorkjaya.bapp',
            'view_mode': 'form',
            'res_id': target_bapp.id,
            'target': 'current',
        }


class YorkjayaBapp(models.Model):
    _name = 'yorkjaya.bapp'
    _description = 'Berita Acara Penyelesaian Pekerjaan (BAPP)'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'create_date desc, id desc'

    name = fields.Char(
        string='Nomor Dokumen BAPP',
        required=True,
        copy=False,
        readonly=True,
        default=lambda self: _('New'),
        tracking=True,
    )
    project_id = fields.Many2one(
        comodel_name='project.project',
        string='Proyek',
        required=True,
        ondelete='cascade',
        tracking=True,
    )
    task_id = fields.Many2one(
        comodel_name='project.task',
        string='Task Pekerjaan',
        required=True,
        ondelete='cascade',
        tracking=True,
    )
    customer_id = fields.Many2one(
        comodel_name='res.partner',
        string='Pelanggan',
        related='project_id.partner_id',
        store=True,
        readonly=True,
    )
    po_number = fields.Char(
        string='Nomor PO',
        related='project_id.po_number',
        store=True,
        readonly=True,
    )
    work_location = fields.Char(
        string='Lokasi Pekerjaan',
        related='project_id.work_location',
        readonly=True,
    )
    supervisor_id = fields.Many2one(
        comodel_name='res.users',
        string='Supervisor Pelaksana',
        default=lambda self: self.env.user,
        required=True,
        tracking=True,
    )
    revision_count = fields.Integer(
        string='Revisi Ke-',
        default=1,
        readonly=True,
        tracking=True,
    )
    submission_date = fields.Date(
        string='Tanggal Pengajuan',
        tracking=True,
    )
    work_summary = fields.Text(
        string='Uraian Penyelesaian Pekerjaan',
        required=True,
        default=lambda self: _('Pekerjaan lapangan telah selesai dilaksanakan dan lulus pemeriksaan Quality Control internal.'),
    )
    acceptance_status = fields.Selection(
        selection=[
            ('draft', 'Draft'),
            ('submitted', 'Diajukan ke Pelanggan'),
            ('approved', 'Disetujui'),
            ('rejected', 'Ditolak'),
        ],
        string='Status BAPP',
        default='draft',
        required=True,
        tracking=True,
    )

    # Respons Pelanggan (UC-09 / L-18)
    customer_representative = fields.Char(
        string='Nama Perwakilan Pelanggan',
        tracking=True,
    )
    customer_response_date = fields.Date(
        string='Tanggal Respons Pelanggan',
        tracking=True,
    )
    signed_bapp_file = fields.Binary(
        string='File BAPP Bertanda Tangan (PDF/Gambar)',
        attachment=True,
    )
    signed_bapp_filename = fields.Char(
        string='Nama File BAPP TTD',
    )
    rejection_notes = fields.Text(
        string='Catatan Penolakan Pelanggan (Satu Butir Per Baris)',
        tracking=True,
    )

    # Relasi Lampiran Hasil QC & Foto Progres
    qc_line_ids = fields.One2many(
        comodel_name='yorkjaya.bapp.qc.line',
        inverse_name='bapp_id',
        string='Lampiran Hasil Pemeriksaan QC',
    )
    progress_photo_ids = fields.Many2many(
        comodel_name='yorkjaya.progress.photo',
        string='Lampiran Foto Bukti Pekerjaan',
    )
    invoice_id = fields.Many2one(
        comodel_name='yorkjaya.invoice',
        string='Draft / Dokumen Invoice',
        readonly=True,
        tracking=True,
    )
    followup_ids = fields.One2many(
        comodel_name='yorkjaya.bapp.revision',
        inverse_name='bapp_id',
        string='Daftar Tindak Lanjut Perbaikan',
    )

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', _('New')) == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('yorkjaya.bapp') or _('New')
        return super().create(vals_list)

    def _populate_bapp_snapshot(self):
        """Mengambil snapshot hasil checklist QC lulus dan foto bukti kerja dari task (UC-09)."""
        self.ensure_one()
        self.qc_line_ids.unlink()

        qc_results = self.env['yorkjaya.qc.result'].search([
            ('task_id', '=', self.task_id.id),
        ])
        line_vals = []
        for idx, res in enumerate(qc_results, start=1):
            line_vals.append({
                'bapp_id': self.id,
                'sequence': idx,
                'item_name': res.item_name,
                'acceptance_criteria': res.acceptance_criteria,
                'source_type': res.source_type or 'internal',
                'result_status': res.result_status,
                'inspection_notes': res.inspection_notes,
                'qc_photo_file': res.qc_photo_file,
            })
        if line_vals:
            self.env['yorkjaya.bapp.qc.line'].create(line_vals)

        reports = self.env['yorkjaya.progress.report'].search([
            ('task_id', '=', self.task_id.id),
        ])
        photos = reports.mapped('photo_ids')
        if photos:
            self.progress_photo_ids = [(6, 0, photos.ids)]

        self.work_summary = _(
            'Pekerjaan "%s" pada proyek "%s" (Nomor PO: %s) telah selesai dilaksanakan '
            'dan lulus seluruh pemeriksaan Quality Control internal.'
        ) % (
            self.task_id.name,
            self.project_id.name,
            self.po_number or '-',
        )

    def action_refresh_snapshot(self):
        """Memperbarui ulang lampiran hasil QC dan foto bukti kerja pada draft BAPP."""
        for rec in self:
            if rec.acceptance_status != 'draft':
                raise UserError(_('Lampiran BAPP hanya dapat diperbarui saat status masih Draft.'))
            rec.task_id.check_stage_gate_qc()
            rec._populate_bapp_snapshot()

    def action_submit_to_customer(self):
        """UC-09 Langkah 5-6: Mengajukan BAPP ke pelanggan setelah lolos Stage Gate QC."""
        for rec in self:
            rec.task_id.check_stage_gate_qc()
            if not rec.qc_line_ids:
                rec._populate_bapp_snapshot()

            rec.write({
                'acceptance_status': 'submitted',
                'submission_date': fields.Date.context_today(rec),
            })

            submitted_stage = self.env['project.task.type'].search([
                ('name', '=', 'BAPP Diajukan'),
            ], limit=1)
            if submitted_stage:
                rec.task_id.write({'stage_id': submitted_stage.id})

            rec.message_post(
                body=_('Dokumen BAPP <b>%s</b> telah diajukan kepada pelanggan pada tanggal %s.')
                % (rec.name, rec.submission_date)
            )

    def action_record_approved(self):
        """UC-09 Langkah 8-9: Mencatat persetujuan pelanggan + unggah file BAPP TTD,
        mengubah stage task ke 'BAPP Disetujui', dan memicu auto-generate Draft Invoice (FR-07).
        """
        for rec in self:
            if rec.acceptance_status != 'submitted':
                raise UserError(_('Persetujuan hanya dapat dicatat untuk BAPP berstatus Diajukan ke Pelanggan.'))
            if not rec.customer_representative:
                raise ValidationError(_('Nama Perwakilan Pelanggan wajib diisi sebelum mencatat persetujuan BAPP.'))
            if not rec.signed_bapp_file:
                raise ValidationError(_('Berkas BAPP yang telah ditandatangani pelanggan wajib diunggah terlebih dahulu.'))

            resp_date = rec.customer_response_date or fields.Date.context_today(rec)
            rec.write({
                'acceptance_status': 'approved',
                'customer_response_date': resp_date,
            })

            approved_stage = self.env['project.task.type'].search([
                ('name', '=', 'BAPP Disetujui'),
            ], limit=1)
            if approved_stage:
                rec.task_id.write({'stage_id': approved_stage.id})

            # Memicu pembentukan Draft Invoice otomatis (integrasi ke model Orang 5)
            if not rec.invoice_id and 'yorkjaya.invoice' in self.env:
                invoice = self.env['yorkjaya.invoice'].create_draft_from_bapp(rec)
                rec.invoice_id = invoice.id

            rec.message_post(
                body=_(
                    'BAPP <b>%s</b> telah <b>DISETUJUI</b> oleh perwakilan pelanggan (%s) pada %s.'
                ) % (rec.name, rec.customer_representative, resp_date)
            )

    def action_record_rejected(self):
        """UC-09 Alternatif 7a -> UC-10: Mencatat penolakan BAPP oleh pelanggan,
        mengembalikan task ke stage 'Pengerjaan', dan membentuk daftar butir perbaikan.
        """
        for rec in self:
            if rec.acceptance_status != 'submitted':
                raise UserError(_('Penolakan hanya dapat dicatat untuk BAPP berstatus Diajukan ke Pelanggan.'))
            if not rec.customer_representative:
                raise ValidationError(_('Nama Perwakilan Pelanggan wajib diisi sebelum mencatat penolakan BAPP.'))
            if not rec.rejection_notes or not rec.rejection_notes.strip():
                raise ValidationError(_(
                    'Catatan penolakan pelanggan wajib diisi (tuliskan satu butir perbaikan per baris).'
                ))

            resp_date = rec.customer_response_date or fields.Date.context_today(rec)
            rec.write({
                'acceptance_status': 'rejected',
                'customer_response_date': resp_date,
            })

            # Kembalikan task ke tahap Pengerjaan (STD & UC-10)
            in_progress_stage = self.env['project.task.type'].search([
                ('name', '=', 'Pengerjaan'),
            ], limit=1)
            if in_progress_stage:
                rec.task_id.write({'stage_id': in_progress_stage.id})

            # Reset verifikasi QC agar wajib dilakukan QC ulang setelah perbaikan
            qc_items = self.env['yorkjaya.qc.result'].search([
                ('task_id', '=', rec.task_id.id),
            ])
            if qc_items:
                qc_items.write({'is_verified': False})

            # Bentuk daftar butir perbaikan per baris catatan penolakan (UC-10)
            if 'yorkjaya.bapp.revision' in self.env:
                lines = [line.strip() for line in rec.rejection_notes.splitlines() if line.strip()]
                for item_desc in lines:
                    self.env['yorkjaya.bapp.revision'].create({
                        'bapp_id': rec.id,
                        'task_id': rec.task_id.id,
                        'project_id': rec.project_id.id,
                        'item_to_fix': item_desc,
                    })

            rec.message_post(
                body=_(
                    'BAPP <b>%s</b> <b>DITOLAK</b> oleh pelanggan (%s) pada %s. '
                    'Task dikembalikan ke tahap Pengerjaan untuk tindak lanjut perbaikan.'
                ) % (rec.name, rec.customer_representative, resp_date)
            )

    def action_print_bapp_pdf(self):
        """Mencetak / mengunduh Dokumen BAPP Digital dalam format QWeb PDF (L-17)."""
        self.ensure_one()
        return self.env.ref('yorkjaya_project_qc.action_report_yorkjaya_bapp').report_action(self)


class YorkjayaBappQcLine(models.Model):
    _name = 'yorkjaya.bapp.qc.line'
    _description = 'Detail Butir Hasil QC pada Dokumen BAPP'
    _order = 'sequence, id'

    bapp_id = fields.Many2one(
        comodel_name='yorkjaya.bapp',
        string='Dokumen BAPP',
        required=True,
        ondelete='cascade',
    )
    sequence = fields.Integer(string='No.', default=1)
    item_name = fields.Char(string='Butir Pemeriksaan', required=True)
    acceptance_criteria = fields.Text(string='Kriteria Kelulusan')
    source_type = fields.Selection(
        selection=[
            ('internal', 'Standar Internal'),
            ('po_special', 'Kriteria Khusus PO'),
        ],
        string='Sumber Standar',
        default='internal',
    )
    result_status = fields.Selection(
        selection=[
            ('pending', 'Belum Diperiksa'),
            ('pass', 'Lulus'),
            ('fail', 'Gagal'),
        ],
        string='Hasil',
        default='pass',
    )
    inspection_notes = fields.Text(string='Catatan Pemeriksaan')
    qc_photo_file = fields.Binary(string='Foto Bukti QC', attachment=True)
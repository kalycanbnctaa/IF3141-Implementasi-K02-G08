# yorkjaya_project_qc

Modul kustom Odoo 17 untuk Sistem Manajemen Proyek, Quality Control Lapangan, BAPP Digital, dan Penagihan pada **PT Yorkjaya Maju Bersama** (Kelompok 08 K02).

## Cakupan Fitur pada Branch Ini (Anggota ke-5)

1. **`FR-12` (`F-10` / `UC-10`) - Tindak Lanjut Perbaikan atas Penolakan BAPP**
   - Model `yorkjaya.bapp.revision` (`models/bapp_revision.py`) untuk pencatatan butir penolakan BAPP, penetapan PIC & batas waktu perbaikan oleh *Project Manager*, pencatatan bukti perbaikan lapangan oleh *Supervisor*, serta verifikasi siklus *Quality Control* (QC) ulang sebelum penerbitan BAPP revisi baru.
   - Wizard interaktif `yorkjaya.bapp.reject.wizard` (`wizard/bapp_reject_wizard.py`) untuk input alasan penolakan pelanggan, usulan/penetapan PIC revisi, dan tenggat perbaikan.
2. **`FR-07` (`F-11` / `UC-11`) - Penyiapan Draft Invoice dan Penerbitan Invoice Final**
   - Model mandiri `yorkjaya.invoice` dan `yorkjaya.invoice.line` (`models/invoice.py`) yang membentuk *Draft Invoice* secara otomatis & idempoten saat dokumen BAPP disetujui pelanggan, mengisolasi data penagihan dari *Supervisor*, memfasilitasi validasi *Invoice Final* serta pencatatan pembayaran oleh *Finance & Accounting*, dan mencetak faktur resmi berformat QWeb PDF (`report/invoice_report*.xml`).

## Menjalankan Linter & Unit Test

```bash
# Validasi standar kode Odoo 17 (odoolint)
pylint --rcfile=.pylintrc custom_addons/yorkjaya_project_qc

# Menjalankan seluruh unit test modul yorkjaya_project_qc
docker compose run --rm web odoo -d odoo_test -i yorkjaya_project_qc --test-enable --test-tags /yorkjaya_project_qc --stop-after-init --without-demo=all
```

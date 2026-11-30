# IF3141 Sistem Informasi — Sistem Manajemen Proyek, QC Lapangan, BAPP & Penagihan (`yorkjaya_project_qc`)

Aplikasi berbasis **Odoo 17 + PostgreSQL 16 (Docker)** untuk pengelolaan proyek instalasi, insulasi, maintenance, dan perbaikan HVAC/chiller pada **PT Yorkjaya Maju Bersama**. Modul utama berada di `custom_addons/yorkjaya_project_qc`.

---

## Prasyarat

- **Docker** (Docker Desktop di Windows/Mac) dan **Git**
- **Python 3.11** (opsional, untuk lint/IDE autocomplete)

---

## Quick Start

1. **Salin dan sesuaikan file environment:**
   ```bash
   cp .env.example .env        # Windows: copy .env.example .env
   ```
   Ubah nilai `POSTGRES_PASSWORD` (dan variabel lain jika diperlukan) di dalam `.env`.

2. **Jalankan container Docker:**
   ```bash
   docker compose up -d
   ```

3. **Install modul `yorkjaya_project_qc` pada database aplikasi (`odoo_app`):**
   ```bash
   docker compose run --rm web odoo -d odoo_app -i yorkjaya_project_qc --stop-after-init
   docker compose restart web
   ```

4. **Buka aplikasi di browser:**
   Akses `http://localhost:8069` dan login menggunakan akun bawaan atau akun role yang telah disiapkan (lihat tabel Akun Pengguna di bawah).

---

## Akun Pengguna & Hak Akses (Role-Based Access Control)

Modul secara otomatis membuat 5 grup keamanan (`security/security.xml`) dan data pengguna awal (`data/seed_users_data.xml`):

| Role / Grup Odoo | Nama Pengguna | Login | Password Default | Cakupan Akses Utama |
|---|---|---|---|---|
| **Administrator** (`group_yorkjaya_admin`) | Administrator Sistem | `admin` / `admin.yorkjaya` | `admin` / `Yorkjaya123!` | Manajemen pengguna & hak akses, akses penuh seluruh modul operasional |
| **Project / Service Manager** (`group_yorkjaya_manager`) | Budi Santoso | `manager.yorkjaya` | `Yorkjaya123!` | Buat/kelola Proyek & PO, Penugasan Kerja, Master Template QC, Verifikasi/Approval BAPP, Rekap Hasil QC, Dashboard |
| **Supervisor Lapangan** (`group_yorkjaya_supervisor`) | Andi Pratama | `supervisor.yorkjaya` | `Yorkjaya123!` | Melihat task yang ditugaskan padanya, input Laporan Progres Harian + foto, isi & selesaikan Checklist QC, ajukan BAPP & tindak lanjut revisi |
| **Finance** (`group_yorkjaya_finance`) | Sari Indah | `finance.yorkjaya` | `Yorkjaya123!` | Melihat Proyek & Nilai Kontrak, verifikasi & kelola Penagihan/Invoice proyek |
| **Direktur** (`group_yorkjaya_director`) | Hendra Wijaya | `director.yorkjaya` | `Yorkjaya123!` | Monitoring operasional proyek, progres harian, rekap QC, BAPP, serta pemberian catatan evaluasi proyek |

> **Catatan Keamanan:** Segera ganti password akun setelah login pertama kali pada lingkungan non-lokal.

---

## Ringkasan Fitur Terintegrasi (`yorkjaya_project_qc`)

1. **Manajemen Proyek / PO & Penugasan Kerja:** Pencatatan proyek berdasarkan jenis pekerjaan (`instalasi`, `insulasi`, `maintenance`, `perbaikan`), nilai kontrak, tenggat waktu, serta distribusi task ke Supervisor Lapangan.
2. **Keamanan & Isolasi Data (RBAC):** Pembatasan akses level model (`ir.model.access.csv`), record rule per Supervisor (`ir.rule`), dan pembatasan field sensitif seperti `contract_value`.
3. **Laporan Progres Harian Lapangan:** Pencatatan persentase progres harian beserta unggahan bukti foto lapangan yang tersinkronisasi otomatis dengan progres task.
4. **Master Template & Pemeriksaan QC Checklist:**
   - Master template standar per jenis pekerjaan lengkap dengan kriteria lulus dan indikator butir wajib (`data/seed_qc_templates.xml`).
   - Pengisian hasil pemeriksaan (`pass`/`fail`), catatan pemeriksaan, foto bukti, verifikasi butir, dukungan kriteria khusus PO, serta mekanisme QC ulang (*re-inspection round*) bila ada butir wajib yang gagal.
5. **Stage Gate & BAPP Digital:** Validasi otomatis kelengkapan QC sebelum pengajuan Berita Acara Pemeriksaan Pekerjaan (BAPP), alur persetujuan, cetak PDF BAPP, serta alur penolakan dan tindak lanjut revisi BAPP.
6. **Penagihan / Invoice Proyek:** Pembuatan draft invoice dari BAPP yang telah disetujui, pencatatan pembayaran, serta cetak dokumen PDF invoice.
7. **Notifikasi, Eskalasi Cron & Dashboard:** Pengingat tenggat waktu otomatis via scheduled action (`ir.cron`) dan ringkasan performa proyek pada Dashboard.

---

## Perintah Operasional (Commands)

| Keperluan | Perintah |
|---|---|
| Jalankan container | `docker compose up -d` |
| Lihat log Odoo | `docker compose logs -f web` |
| Hentikan container (data tetap) | `docker compose down` |
| Hentikan & hapus volume data | `docker compose down -v` |
| Restart setelah ubah kode Python | `docker compose restart web` |
| Install modul `yorkjaya_project_qc` | `docker compose run --rm web odoo -d odoo_app -i yorkjaya_project_qc --stop-after-init` |
| Upgrade modul `yorkjaya_project_qc` | `docker compose run --rm web odoo -d odoo_app -u yorkjaya_project_qc --stop-after-init` |
| Jalankan seluruh unit test (48 test) | `docker compose run --rm web odoo -d odoo_test -i yorkjaya_project_qc --test-enable --test-tags /yorkjaya_project_qc --stop-after-init --without-demo=all` |
| Backup database & filestore | `./scripts/export_db.sh` (Windows CMD: `scripts\export_db.cmd`) |
| Restore database & filestore | `./scripts/import_db.sh` (Windows CMD: `scripts\import_db.cmd`) |

Catatan:

- Gunakan `docker compose run --rm web odoo ...`, bukan `exec`: hanya `run` melewati entrypoint yang memasang koneksi database dari `.env`.
- Perubahan file XML dan Python dimuat ulang otomatis (`--dev=reload,xml`); perubahan model (field baru) tetap perlu **Upgrade modul**.
- Menjalankan test untuk kedua kalinya pada `odoo_test` yang sama: hapus `odoo_test` terlebih dahulu atau ganti `-i` dengan `-u`.
- Backup menyimpan dump database dan filestore ke `dump/` (tidak di-commit). Restore **menimpa** database `ODOO_DB_NAME` dan harus dipulihkan ke nama database yang sama dengan saat di-export.

---

## Struktur Direktori

```text
.
├── config/
│   ├── odoo.conf                # Konfigurasi Odoo untuk development
│   └── odoo.prod.conf.example   # Contoh konfigurasi deployment
├── custom_addons/
│   └── yorkjaya_project_qc/
│       ├── __manifest__.py      # Deklarasi modul, dependensi, dan urutan pemuatan data/view
│       ├── data/                # Sequence penomoran, cron job, seed user, & template QC awal
│       ├── models/              # Logika bisnis: project_po, task_assignment, progress_report,
│       │                        # qc_template, qc_result, bapp, bapp_revision, invoice,
│       │                        # notification_cron, project_dashboard
│       ├── report/              # Template & definisi QWeb PDF untuk BAPP dan Invoice
│       ├── security/            # Grup keamanan, ir.rule, dan ir.model.access.csv
│       ├── tests/               # 48 unit test terintegrasi (Project, RBAC, Progress, QC, BAPP, Invoice, Dashboard)
│       ├── views/               # Tampilan form, tree, search, dashboard, dan navigasi menu
│       └── wizard/              # Wizard catatan direktur & penolakan BAPP
├── dump/                        # Hasil backup (di-ignore git)
├── scripts/                     # Skrip backup/restore (.sh dan .cmd)
└── .env.example                 # Contoh variabel lingkungan; salin ke .env
```

---

## IDE dan Lint (Opsional)

Salin source Odoo agar editor bisa autocomplete (folder `.odoo-src` di-ignore git):

```bash
mkdir .odoo-src
docker compose run --rm -T --no-deps --entrypoint tar web cf - -C /usr/lib/python3/dist-packages --exclude=static --exclude=i18n --exclude=i18n_extra --exclude='l10n_*' --exclude='*.po' --exclude='*.pot' --exclude=demo --exclude=__pycache__ odoo | tar xf - -C .odoo-src
```

Tambahkan konfigurasi berikut pada `.vscode/settings.json`:

```json
{
  "python.analysis.extraPaths": ["./.odoo-src"]
}
```

Linting dengan Pylint:

```bash
python3.11 -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
pylint --rcfile=.pylintrc custom_addons/yorkjaya_project_qc
```

---

## Troubleshooting

- **Port 8069 terpakai:** Ubah `ODOO_PORT` di `.env`, lalu jalankan `docker compose up -d`.
- **Docker belum menyala:** Jalankan Docker Desktop / daemon terlebih dahulu.
- **`variable is missing a value`:** File `.env` belum dibuat atau belum diisi.
- **Skrip `.sh` error `Permission denied` atau `\r`:** Jalankan `chmod +x scripts/*.sh`; di Windows gunakan skrip `.cmd` dari Command Prompt atau jalankan `.sh` di WSL.
- **Modul tidak muncul di Apps:** Aktifkan **Developer Mode** di Settings Odoo, lalu buka **Apps → Update Apps List**.

---

## Keamanan: Development vs Deployment

Konfigurasi di repository ini ditujukan untuk development lokal: kredensial diambil dari `.env`, database tidak membuka port ke host, dan `admin_passwd` sengaja tidak diset. Untuk deployment produksi, mulai dari `config/odoo.prod.conf.example` (set `admin_passwd`, `list_db = False`, `proxy_mode`, worker, batas memori) dan jangan memakai `--dev`.
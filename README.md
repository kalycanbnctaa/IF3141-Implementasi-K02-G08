# IF3141 Sistem Informasi: Sistem Manajemen Proyek, QC Lapangan, BAPP, dan Penagihan

| Item | Isi |
|---|---|
| Kelompok | G08 |
| Kelas | K02 |
| Sistem | Sistem Manajemen Proyek dan Quality Control Lapangan Berbasis Odoo (`yorkjaya_project_qc`) |
| Perusahaan | PT Yorkjaya Maju Bersama |

| NIM | Nama |
|---|---|
| 13524017 | Aziza Dharma Putri |
| 13524071 | Kalyca Nathania B. Manullang |
| 13524077 | Yavie Azka Putra Araly |
| 13524080 | Renuno Yuqa Frinardi |
| 13524113 | Fauzan Mohamad Abdul Ghani |
| 13524116 | Eliana Natalie Widjojo |

## Deskripsi Sistem

Sistem ini dibangun di atas Odoo 17 Community dan PostgreSQL 16 yang dijalankan lewat Docker. Sistem menggantikan progress report manual dan koordinasi lewat grup percakapan dengan satu tempat pencatatan untuk proyek, penugasan supervisor dan teknisi, progres harian beserta foto, pemeriksaan Quality Control (QC), Berita Acara Penyelesaian Pekerjaan (BAPP), dan penagihan.

Setiap pekerjaan melewati tahapan Ditugaskan, Sedang Dikerjakan, Siap QC, Lolos QC, BAPP Diajukan, dan BAPP Disetujui. Pengajuan BAPP dikunci sampai seluruh butir wajib checklist QC lulus dan terverifikasi. Setelah BAPP disetujui pelanggan, sistem membuat draft invoice yang diperiksa dan diterbitkan oleh Finance and Accounting. Direktur dan manajer memantau progres, QC, BAPP, dan penagihan lewat dashboard, sedangkan setiap role hanya melihat data sesuai kewenangannya.

## Prasyarat

- Docker (Docker Desktop di Windows atau Mac) dan Git
- Python 3.11 (opsional, untuk lint dan autocomplete)

## Cara Menjalankan Sistem

Nama database mengikuti `ODOO_DB_NAME` pada file `.env` (bawaan `odoo_app`). Seluruh perintah di bawah memakai nama bawaan, sesuaikan jika kamu mengubahnya.

1. Salin file environment lalu ganti nilai `POSTGRES_PASSWORD` di `.env`.
   ```bash
   cp .env.example .env
   ```
   ![Hasil langkah 1](docs/images/langkah-1.png)
2. Jalankan container.
   ```bash
   docker compose up -d
   ```
   ![Hasil langkah 2](docs/images/langkah-2.png)
3. Install modul pada database `odoo_app`, lalu restart web.
   ```bash
   docker compose run --rm web odoo -d odoo_app -i yorkjaya_project_qc --stop-after-init --without-demo=all
   docker compose restart web
   ```
   ![Hasil langkah 3](docs/images/langkah-3.png)
4. Buka `http://localhost:8069` dan login dengan salah satu akun pada tabel di bawah.
   ![Hasil langkah 4](docs/images/langkah-4.png)

## Akun dan Hak Akses

Semua akun memakai password `yorkjaya123`. Ganti password jika dipakai di luar komputer lokal.

| Role | Login | Cakupan Akses Utama |
|---|---|---|
| Administrator Internal | `admin@ymb.example.com` | Mengelola pengguna dan hak akses |
| Project Manager | `pm@ymb.example.com` | Proyek dan PO, penugasan, template QC, penetapan PIC revisi BAPP, verifikasi QC ulang, dashboard |
| Service Manager | `sm@ymb.example.com` | Sama dengan Project Manager untuk pekerjaan servis |
| Project Supervisor | `psup@ymb.example.com` | Progres harian, checklist QC, BAPP, dan perbaikan pada task miliknya |
| Field Supervisor | `fsup@ymb.example.com` | Sama dengan Project Supervisor |
| Finance and Accounting | `finance@ymb.example.com` | Nilai kontrak, draft dan final invoice, pencatatan pembayaran |
| Direktur | `direktur@ymb.example.com` | Dashboard read-only dan pemberian arahan |

## Ringkasan Fitur

1. Manajemen proyek, PO, dan penugasan kerja
2. Hak akses berbasis peran dan isolasi data per supervisor
3. Laporan progres harian dengan foto bukti dan penanda input tertunda
4. Template dan hasil checklist QC dengan putaran QC ulang, serta butir tambahan bersumber Kriteria Khusus PO
5. Stage gate QC dan BAPP digital dengan cetak PDF
6. Tindak lanjut penolakan BAPP sampai BAPP revisi diajukan
7. Draft invoice otomatis, invoice final, pelunasan, dan cetak PDF
8. Notifikasi keterlambatan, pengingat progres harian, dan dashboard

## Alur Demo Revisi BAPP

1. Supervisor mengajukan BAPP, lalu mencatat penolakan pelanggan lewat tombol Catat Ditolak.
2. Project Manager menetapkan PIC dan tenggat pada tiap butir perbaikan.
3. Supervisor mengisi catatan hasil perbaikan lalu menekan Tandai Selesai Diperbaiki.
4. Setelah seluruh butir selesai diperbaiki, task kembali berstatus Siap QC. Supervisor mengisi ulang checklist QC dan menandai Terverifikasi.
5. Project Manager menekan Verifikasi Lulus QC Ulang pada tiap butir perbaikan.
6. Supervisor menekan Selesaikan Pemeriksaan QC sehingga task berstatus Lolos QC.
7. Supervisor menekan Buat BAPP Revisi Baru, lalu mengajukannya kembali ke pelanggan.

## Batasan dan Perbedaan dengan Rancangan

- Modul Project dan Invoicing bawaan Odoo tidak dipakai. Proyek, task, BAPP, dan invoice dibuat sebagai model custom karena Odoo Community tidak memiliki Studio.
- Penguncian sesi otomatis 30 menit dan pemblokiran login 15 menit (QR-2) belum diimplementasikan.
- Nilai draft invoice diambil dari nilai kontrak dibagi rata per task yang belum ditagih. Finance dapat mengubahnya sebelum invoice diterbitkan.
- Operasi offline tidak tersedia. Pencatatan tertunda memakai penanda delay sync.
- Administrator Internal dapat mengubah hak akses pengguna, sehingga pemisahan data keuangan bergantung pada tata kelola.
- Butir QC yang berasal dari template terkunci di level model. Hanya Project/Service Manager yang dapat mengubah butir wajib, kriteria, dan sumber standar. Supervisor hanya mengisi hasil dan verifikasi, serta dapat menambah butir bersumber Kriteria Khusus PO.
- Perubahan status task, BAPP, revisi BAPP, dan invoice hanya dapat dilakukan lewat tombol aksi resmi. Izin diperiksa di server pada tiap aksi, lalu status ditulis dengan hak sistem, sehingga tidak dapat diubah lewat pemanggilan API langsung.
- Supervisor berperan sebagai pencatat persetujuan atau penolakan pelanggan karena pelanggan tidak memiliki akun Odoo. Kontrolnya bergantung pada tata kelola dan jejak chatter.
- Verifikasi QC ulang pada butir perbaikan BAPP hanya dapat dilakukan Project/Service Manager, agar pelaksana tidak memverifikasi pekerjaannya sendiri.
- Status proyek menjadi Penagihan atau Selesai hanya setelah seluruh task berstatus BAPP Disetujui, tidak ada draft invoice tersisa, dan (untuk Selesai) semua invoice lunas.
- Lokasi pekerjaan diisi manual pada form proyek (`site_location`) dan tampil di BAPP.
- Data perusahaan, nama pengguna, dan alamat email pada repository ini adalah data fiktif.

## Perintah Operasional

| Keperluan | Perintah |
|---|---|
| Jalankan container | `docker compose up -d` |
| Lihat log Odoo | `docker compose logs -f web` |
| Hentikan container (data tetap) | `docker compose down` |
| Hentikan dan hapus data | `docker compose down -v` |
| Upgrade modul | `docker compose run --rm web odoo -d odoo_app -u yorkjaya_project_qc --stop-after-init` |
| Jalankan unit test | `docker compose run --rm web odoo -d odoo_test -i yorkjaya_project_qc --test-enable --test-tags /yorkjaya_project_qc --stop-after-init --without-demo=all` |
| Backup database | `./scripts/export_db.sh` (Windows: `scripts\export_db.cmd`) |
| Restore database | `./scripts/import_db.sh` (Windows: `scripts\import_db.cmd`) |

## Struktur Direktori

```text
.
├── config/                      Konfigurasi Odoo
├── custom_addons/
│   └── yorkjaya_project_qc/     Modul utama (models, views, security, data, report, wizard, tests)
├── scripts/                     Skrip backup dan restore
├── dump/                        Hasil backup (di-ignore git)
└── .env.example                 Contoh variabel lingkungan
```

## Kesimpulan dan Saran

Sistem berhasil mengintegrasikan pencatatan progres, pemeriksaan QC, BAPP, dan penagihan dalam satu alur yang dapat dilacak dan dibatasi sesuai peran. Stage gate QC mencegah BAPP diajukan sebelum pekerjaan memenuhi kriteria, dan draft invoice terbentuk otomatis setelah BAPP disetujui.

Untuk pengembangan berikutnya, disarankan menambahkan penguncian sesi dan pembatasan login, aturan penagihan berbasis termin, serta integrasi dengan modul akuntansi bawaan Odoo. Pengujian bersama pengguna lapangan juga diperlukan sebelum sistem dipakai pada proyek nyata.
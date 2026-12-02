# yorkjaya_project_qc

Modul kustom Odoo 17 untuk Sistem Manajemen Proyek, Quality Control Lapangan, BAPP Digital, dan Penagihan pada PT Yorkjaya Maju Bersama (Kelompok G08, Kelas K02).

## Cakupan

Proyek dan PO, penugasan kerja, hak akses berbasis peran, laporan progres harian dengan foto, notifikasi keterlambatan, template dan hasil checklist QC, stage gate sebelum BAPP, BAPP digital, tindak lanjut penolakan BAPP, draft dan final invoice, serta dashboard pemantauan.

## Linter dan Unit Test

    pylint --rcfile=.pylintrc custom_addons/yorkjaya_project_qc
    docker compose run --rm web odoo -d odoo_test -i yorkjaya_project_qc --test-enable --test-tags /yorkjaya_project_qc --stop-after-init --without-demo=all
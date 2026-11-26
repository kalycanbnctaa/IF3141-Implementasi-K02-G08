{
    "name": "Yorkjaya Project & QC Management",
    "summary": "Sistem Manajemen Proyek, Quality Control Lapangan, BAPP, dan Penagihan PT Yorkjaya Maju Bersama",
    "version": "17.0.1.0.0",
    "license": "LGPL-3",
    "author": "IF3141",
    "category": "Services/Project",
    "depends": ["base", "mail", "project", "hr"],
    "application": True,
    "data": [
        # 1. Security
        "security/security.xml",
        "security/ir.model.access.csv",
        # 2. Data Awal (Sequence & Seed)
        "data/sequence_data.xml",
        # 3. Views (Fitur Orang 1: Proyek/PO & Penugasan Kerja)
        "views/project_po_views.xml",
        "views/task_views.xml",
        # 4. Menu Utama (Wajib paling akhir)
        "views/menus.xml",
    ],
    "demo": [],
}
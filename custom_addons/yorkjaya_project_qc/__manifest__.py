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
        # 1. Security (Group, ACL, Record Rules)
        "security/security.xml",
        "security/ir.model.access.csv",
        # 2. Data Awal (Sequence & Master Seed)
        "data/sequence_data.xml",
        # 3. Views (Tampilan Fitur Orang 1 - Orang 6)
        "views/project_po_views.xml",
        "views/task_views.xml",
        "views/bapp_revision_views.xml",
        "views/invoice_views.xml",
        # 4. Wizard & Report PDF
        "report/invoice_report_template.xml",
        "report/invoice_report.xml",
        # 5. Menu Utama (Wajib paling akhir)
        "views/menus.xml",
    ],
    "demo": [],
}

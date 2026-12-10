"""The folders PMS MANAGER reads, one per role. Set on each PC in Importer > Folders ... (drive letters differ per PC),
saved in folders.json in the data folder, so updates keep them. A role left empty uses the default below."""
import json
import os

from . import db

FILE = os.path.join(db.DATA_DIR, 'folders.json')
_O = r'Z:\PPC\Global\1-Office\2-Phase 2.2'
ROLES = [   # (key, label, default)
    ('office', 'Office documents (top folder; everything under it goes to the document library)', _O),
    ('daily', 'Our daily PMS reports (year \\ month folders)', _O + r'\4-Reporting\1-Daily Reports'),
    ('weekly', 'Weekly reports (Weekly Meeting yyyy.mm.dd folders)', _O + r'\4-Reporting\7-Weekly Report'),
    ('mom', 'MOM & Letters', _O + r'\3-MOM & Letter'),
    ('invoices', 'Invoices (WPA)', _O + r'\2-WPA'),
    ('contractor', "Contractors' own files", r'Z:\Subcontractor'),
    ('scans', "Contractors' scanned daily reports", _O + r'\4-Reporting\2-Scan Daily Report'),
    ('pdfs', "Contractors' PDFs to store in the database", r'Z:\Subcontractor\PPC'),
]
DEFAULT = {k: d for k, _, d in ROLES}


def load():
    try:
        with open(FILE, encoding='utf-8') as f:
            saved = json.load(f)
    except (OSError, ValueError):
        saved = {}
    return {k: (saved.get(k) or '').strip() or DEFAULT[k] for k in DEFAULT}


def save(d):
    os.makedirs(os.path.dirname(FILE), exist_ok=True)
    with open(FILE, 'w', encoding='utf-8') as f:
        json.dump({k: (d.get(k) or '').strip() for k in DEFAULT}, f, indent=1, ensure_ascii=False)


def get(role):
    return os.path.normpath(load()[role])

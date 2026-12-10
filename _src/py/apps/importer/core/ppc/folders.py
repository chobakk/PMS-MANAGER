"""The folders PMS MANAGER reads, one per role. Set on each PC in Importer > File > Folders ... (drive letters differ per PC),
saved in folders.json in the data folder, so updates keep them. There are no defaults: a role left empty is not read."""
import json
import os

from . import db

FILE = os.path.join(db.DATA_DIR, 'folders.json')
ROLES = [   # (key, label)
    ('office', 'Office documents (top folder; everything under it goes to the document library)'),
    ('daily', 'Our daily PMS reports (year \\ month folders)'),
    ('weekly', 'Weekly reports (Weekly Meeting yyyy.mm.dd folders)'),
    ('mom', 'MOM & Letters'),
    ('invoices', 'Invoices (WPA)'),
    ('contractor', "Contractors' own files"),
    ('scans', "Contractors' scanned daily reports"),
    ('pdfs', "Contractors' PDFs to store in the database"),
]
KEYS = [k for k, _ in ROLES]


def load():
    try:
        with open(FILE, encoding='utf-8') as f:
            saved = json.load(f)
    except (OSError, ValueError):
        saved = {}
    return {k: (saved.get(k) or '').strip() for k in KEYS}


def save(d):
    os.makedirs(os.path.dirname(FILE), exist_ok=True)
    with open(FILE, 'w', encoding='utf-8') as f:
        json.dump({k: (d.get(k) or '').strip() for k in KEYS}, f, indent=1, ensure_ascii=False)


def get(role):
    """the folder set for role, or '' when none is set (then that kind of file is not read)"""
    p = load()[role]
    return os.path.normpath(p) if p else ''


def missing(role):
    """the plain message when a step needs a folder that is not set"""
    return f'No folder set for "{dict(ROLES)[role]}". Choose one in the Importer: File > Folders ...'

"""What an Excel file is about, read from its sheet names and the labels near the top of its sheets (the file name only as a
fallback), so a renamed file is still loaded the right way.  describe(path) -> (kind, loader) where loader is the main loader's
file type ('DailyPMS') or None (table reader / cells only)."""
import os, re

# (kind, loader, test(sheet names lower, labels lower))  first match wins
SIGNS = [
    ('Daily report', 'DailyPMS', lambda sh, lb: any(re.fullmatch(r'pms\s*(\(\d+\))?', s) for s in sh) and 'activities' in lb and 'plan%' in lb
                                               and any(s.startswith('man power') or s.startswith('machinery') or s == 'narrative' for s in sh)),
    ('PMS', None, lambda sh, lb: 'activities' in lb and 'plan%' in lb and 'actual%' in lb),
    ('P6 activity export', None, lambda sh, lb: 'activity id' in lb and ('original duration' in lb or 'activity name' in lb) and ('start' in lb or 'finish' in lb)),
    ('Invoice', None, lambda sh, lb: any('invoice' in s or 'صورت وضعیت' in s for s in sh) or any('صورت وضعیت' in x or 'invoice' in x for x in lb)),
    ('Estimate', None, lambda sh, lb: any('برآورد' in x or 'براورد' in x or 'estimate' in x for x in lb)),
    ('Piping joints', None, lambda sh, lb: any(x.startswith('joint') for x in lb) and 'line' in ' '.join(lb)),
    ('Plan / S-curve', None, lambda sh, lb: any('s-curve' in x or 's curve' in x for x in list(lb) + sh)),
    ('Manpower', None, lambda sh, lb: any('man power' in s or 'manpower' in s or 'نیروی انسانی' in s for s in sh)
                                    or any(x in ('man power', 'manpower', 'trade', 'نیروی انسانی', 'منابع انسانی') for x in lb)),
    ('Machinery', None, lambda sh, lb: any('machin' in s or 'ماشین' in s for s in sh) or any('machinery' in x or 'ماشین آلات' in x for x in lb)),
    ('Weekly report', None, lambda sh, lb: any('weekly' in x or 'هفتگی' in x for x in list(lb) + sh)),
]
_seen = {}


def _labels(path, rows=40, cols=60, sheets=12):
    from .xlsb import open_any
    wb = open_any(path)
    names = wb.sheet_names()
    lb = set()
    for s in names[:sheets]:
        try:
            for r, cells in wb.rows(s, max_col=cols, max_row=rows):
                lb.update(v.strip().lower() for v in cells.values() if isinstance(v, str) and 0 < len(v.strip()) < 80)
        except Exception:
            continue
    return [n.strip().lower() for n in names], lb


def describe(path):
    """(kind, loader); kind is 'Unrecognized' when neither the content nor a file-name rule knows it"""
    key = (path, os.path.getmtime(path) if os.path.exists(path) else 0)
    if key in _seen:
        return _seen[key]
    out = None
    if path.lower().endswith(('.xlsx', '.xlsm', '.xlsb')):
        try:
            sh, lb = _labels(path)
            out = next(((k, ld) for k, ld, t in SIGNS if t(sh, lb)), None)
        except Exception:
            out = None
    if out is None:
        from . import filerules
        r = filerules.rule_for(os.path.basename(path))
        out = (r['name'], None) if r else ('Unrecognized', None)
    _seen[key] = out
    return out


def loader_kind(path):
    try:
        return describe(path)[1]
    except Exception:
        return None

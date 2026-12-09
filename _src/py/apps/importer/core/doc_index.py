"""Document library from the command line / the Import tab (2026-11-18).

    python -I doc_index.py                     update both libraries (new / changed files only)
    python -I doc_index.py --cnt | --main      only the contractor library (PPC_Soleh_Docs) / the office library
    python -I doc_index.py --file <path> ...   these files only (each goes to its own library)
    python -I doc_index.py --file <path> --dry-run   only say where they would go
    python -I doc_index.py --folder <dir> ...  new / changed files of these folders (the Import tab uses this)
    python -I doc_index.py --ocr [--main | --cnt]   text of scanned PDFs (Windows OCR, offline) for searching
    python -I doc_index.py --cnt-tables [--again]   contractors' daily Excels in the library -> cnt.* tables
Stop: create loads\\doc_index.stop (the Import tab's Stop button does) - stops after the current batch.
See ppc/docindex.py.
"""
import os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
TMPDIR = r'D:\CLAUDE\_tmp' if os.path.isdir(r'D:\CLAUDE') else os.path.join(HERE, 'loads', 'tmp')
os.makedirs(TMPDIR, exist_ok=True)
os.environ['TMP'] = os.environ['TEMP'] = TMPDIR          # never C:
from ppc import docindex as DI  # noqa: E402

if __name__ == '__main__':
    a = sys.argv[1:]
    if '--file' in a:
        files = [x for x in a if not x.startswith('--')]
        if '--dry-run' in a:
            for f in files:
                print(f'{os.path.basename(f)}: {DI.where_to(f)}')
            sys.exit(0)
        DI.index_files(files)
        sys.exit(0)
    try:
        os.remove(DI.STOP_FILE)          # a Stop pressed for an earlier run
    except OSError:
        pass
    if '--cnt-tables' in a:
        from ppc import cntsheets as CS
        r = CS.build(DI.CNT_DB, again='--again' in a, stop=DI.stop_requested, dry='--dry-run' in a)
        print(f'contractor tables: {r}')
        sys.exit(0)
    if '--ocr' in a:
        from ppc import features as F
        dbs = [DI.CNT_DB] if '--cnt' in a else ([DI.MAIN_DB] if '--main' in a else [DI.MAIN_DB, DI.CNT_DB])
        if '--dry-run' in a:
            print(f'would read the text of not-yet-read PDFs in {dbs} with Windows OCR (languages: {F.ocr_languages()})')
            sys.exit(0)
        for d in dbs:
            if DI.stop_requested():
                break
            F.ocr_pdfs(d, stop=DI.stop_requested)
        sys.exit(0)
    if '--folder' in a:
        folders = [x for x in a if not x.startswith('--')]
        if '--dry-run' in a:
            for f in folders:
                print(f'would update the document library from {f} (new and changed files only; contractor files -> {DI.CNT_DB})')
            sys.exit(0)
        r = DI.index_folders(folders)
        print('stopped by the user - the rest is read next time' if DI.stop_requested() else f'finished: {r}')
        sys.exit(0)
    if '--dry-run' in a:
        print('would update the whole document library (new and changed files only)')
        sys.exit(0)
    both = '--main' not in a and '--cnt' not in a
    DI.run(main=both or '--main' in a, cnt=both or '--cnt' in a, content='--no-content' not in a, stop=DI.stop_requested)

"""Management outputs of the PMS MANAGER Importer (2026-11-24)

monthly_pptx(path)   monthly report for management as PowerPoint (.pptx written with zipfile + raw OOXML, no pip):
                     title, KPIs, S-curve (native PowerPoint shapes: grid, plan + actual lines), units, disciplines,
                     top delays, contractors' weekly SPI + manpower
brief_fa()           one-page Persian summary (WhatsApp / e-mail ready) from insights.brief() + forecast()
export_all(path)     everything in one Excel workbook (summary, units, disciplines, delays, contractor SPI, manpower,
                     6M tracking, open MOM actions, latest invoices)
UI: add_menu(app, menubar) -> menu "Reports";  show_brief(app), ask_pptx(app), ask_export_all(app)
Data: ppc/insights.py (cache.* tables) - read only.
"""
import datetime as dt
import os
import zipfile
from xml.sax.saxutils import escape

from ppc import db
from ppc import insights as I
import app_tools as T

TEAL, ORANGE, RED, GREEN, GREY = '1F6F8B', 'E8542B', 'C00000', '2E9E4F', '5B6770'
SW, SH = 12192000, 6858000          # 16:9
EMU = 12700                          # 1 pt


def f(v):
    return I.f(v)


def pct(v, d=2):
    x = f(v)
    return '' if x is None else f'{x:.{d}%}'


# ------------------------------------------------------------------ data
def collect():
    """everything the outputs need, in one place (a few SQL round trips)"""
    b, units, disc, delays, mp = I.report_data()
    try:
        fc = I.forecast()
    except Exception:
        fc = None
    month = None
    if fc and fc.get('curve'):
        act = [(d, a) for d, p, a in fc['curve'] if a is not None]
        if act:
            last_d, last_a = act[-1]
            old = [x for x in act if x[0] <= last_d - dt.timedelta(days=30)]
            pl = {d: p for d, p, a in fc['curve']}
            if old:
                month = {'actual': last_a - old[-1][1],
                         'plan': (pl.get(last_d) or 0) - (pl.get(old[-1][0]) or 0) if pl.get(last_d) is not None and pl.get(old[-1][0]) is not None else None,
                         'from': old[-1][0], 'to': last_d}
    return {'b': b, 'units': units, 'disc': disc, 'delays': delays, 'mp': mp, 'fc': fc, 'month': month}


# ------------------------------------------------------------------ 29 Persian one-page summary
FA_DIGITS = str.maketrans('0123456789%', '۰۱۲۳۴۵۶۷۸۹٪')


def fad(s):
    return str(s).translate(FA_DIGITS)


def brief_fa(d=None):
    d = d or collect()
    b, fc, mo = d['b'], d['fc'], d['month']
    day = b.get('day') or ''
    L = ['📊 خلاصه وضعیت پروژه - فاز ۲-۲ پالایشگاه آبادان',
         f'تاریخ داده: {fad(T.jalali(day))} ({day})' if day else 'تاریخ داده: -', '']
    a, p = b.get('actual'), b.get('plan')
    if a is not None:
        L.append(f'▪ پیشرفت واقعی: {fad(pct(a))}')
    if p is not None:
        L.append(f'▪ پیشرفت برنامه‌ای: {fad(pct(p))}')
    if a is not None and p is not None:
        g = a - p
        L.append(f'▪ انحراف: {fad(f"{g:+.2%}")} ' + ('(جلوتر از برنامه)' if g >= 0 else '(عقب‌تر از برنامه)'))
        if p:
            L.append(f'▪ SPI کل پروژه: {fad(f"{a / p:.2f}")}')
    if a is not None and b.get('actual_week_ago') is not None:
        L.append(f'▪ پیشرفت ۷ گزارش اخیر: {fad(pct(a - b["actual_week_ago"]))}')
    if mo:
        L.append(f'▪ پیشرفت ۳۰ روز اخیر: واقعی {fad(pct(mo["actual"]))}' + (f' / برنامه {fad(pct(mo["plan"]))}' if mo.get('plan') is not None else ''))
    if b.get('mp'):
        L.append(f'▪ نیروی انسانی آخرین روز: {fad(f"{b["mp"]:,.0f}")} نفر' + (f' (میانگین هفته قبل {fad(f"{b["mp_avg"]:,.0f}")})' if b.get('mp_avg') else ''))
    if fc:
        L.append('')
        L.append('🔮 پیش‌بینی پایان کار:')
        L.append(f'▪ پایان طبق برنامه: {fad(T.jalali(fc["plan_finish"]))}')
        for n_, lab in ((30, '۳۰'), (90, '۹۰'), (180, '۱۸۰')):
            r = fc['rates'].get(n_)
            if r:
                L.append(f'▪ با سرعت {lab} روز اخیر: ' + (fad(T.jalali(r[1])) if r[1] else 'نامشخص (پیشرفتی نبوده)'))
        if fc.get('needed_rate') is not None:
            L.append(f'▪ سرعت لازم برای رسیدن به برنامه: {fad(f"{fc["needed_rate"] * 7:.2%}")} در هفته')
    if b.get('spi'):
        L.append('')
        L.append('🏗 پیمانکاران (SPI هفتگی):')
        for c, pkg, spi, prev in b['spi']:
            x, pv = f(spi), f(prev)
            if x is None:
                continue
            arrow = '' if pv is None else (' ⬆' if x > pv + 0.005 else ' ⬇' if x < pv - 0.005 else ' ➡')
            mark = '🟢' if x >= 0.95 else '🟡' if x >= 0.8 else '🔴'
            L.append(f'{mark} {c} ({pkg}): {fad(f"{x:.2f}")}{arrow}' + (f' - هفته قبل {fad(f"{pv:.2f}")}' if pv is not None else ''))
    if d['delays']:
        L.append('')
        L.append('⚠ بیشترین تأخیرها:')
        for x in d['delays'][:5]:
            late = f(x[6])
            L.append(f'▪ {x[0]} - {x[1][:60]}' + (f' (واحد {x[2]})' if x[2] else '') + (f' - {fad(int(late))} روز گذشته از پایان برنامه' if late and late > 0 else ''))
    probs = []
    if day:
        age = (dt.date.today() - dt.date.fromisoformat(day)).days
        if age > 2:
            probs.append(f'آخرین PMS روزانه {fad(age)} روز پیش است')
    if b.get('missing_days'):
        probs.append(f'{fad(b["missing_days"])} روز از ۳۰ روز اخیر PMS روزانه ندارد')
    if b.get('actions'):
        o, late = b['actions']
        if o:
            probs.append(f'{fad(o)} اقدام باز صورتجلسات' + (f' ({fad(late)} مورد گذشته از موعد)' if late else ''))
    if probs:
        L.append('')
        L.append('📌 موارد قابل توجه:')
        L += ['▪ ' + x for x in probs]
    L += ['', f'واحد برنامه‌ریزی و کنترل پروژه - {fad(T.jalali(dt.date.today()))}']
    return '\n'.join(L)


# ------------------------------------------------------------------ 30 export everything
def export_all(path, log=lambda m: None):
    d = collect()
    b, fc = d['b'], d['fc']
    summary = [['Data date', b.get('day') or ''], ['Data date (Persian)', T.jalali(b.get('day')) if b.get('day') else ''],
               ['Actual', b.get('actual') if b.get('actual') is not None else ''], ['Plan', b.get('plan') if b.get('plan') is not None else '']]
    if b.get('actual') is not None and b.get('plan') is not None:
        summary.append(['Gap (actual - plan)', b['actual'] - b['plan']])
    if b.get('actual_week_ago') is not None and b.get('actual') is not None:
        summary.append(['Last 7 reports', b['actual'] - b['actual_week_ago']])
    if d['month']:
        summary.append(['Last 30 days actual', d['month']['actual']])
    summary += [['Manpower (last day)', b.get('mp') or ''], ['Manpower (week before, average)', b.get('mp_avg') or '']]
    if fc:
        summary.append(['Plan finish', fc['plan_finish'].isoformat()])
        for n_ in (30, 90, 180):
            r = fc['rates'].get(n_)
            if r:
                summary.append([f'Finish at the {n_}-day pace', r[1].isoformat() if r[1] else 'never'])
        summary.append(['Needed per week to finish on plan', fc['needed_rate'] * 7])
    summary += [['', '']] + [[lv, t] for lv, t in b.get('alerts', [])]
    summary.append(['Made', f'{dt.datetime.now():%Y-%m-%d %H:%M} - PMS MANAGER Importer'])
    log('units, disciplines, delays ...')
    sheets = [('Summary', ['Item', 'Value'], summary),
              ('Units', ['Unit', 'Name', 'Plan', 'Actual'], [[u[0], u[1], f(u[2]), f(u[3])] for u in d['units']]),
              ('Disciplines', ['Discipline', 'Plan', 'Actual', 'Last 7 days (weighted)'], [[x[0], f(x[1]), f(x[2]), f(x[3])] for x in d['disc']]),
              ('Delays', ['Activity ID', 'Activity', 'Unit', 'Contractor', 'Plan finish', 'Actual', 'Days past plan finish'],
               [x[:5] + [f(x[5]), x[6]] for x in d['delays']])]
    log('contractors ...')
    spi = db.query("SELECT Contractor, Package, WeekLabel, CONVERT(varchar(10), WeekEndDate, 23), WeekEndJalali, CAST(PlanValue AS varchar(30)), "
                   "CAST(ActualValue AS varchar(30)), CAST(SPI AS varchar(30)), Basis FROM cache.SPI ORDER BY Contractor, Package, WeekEndDate DESC")
    sheets.append(('Contractors SPI', ['Contractor', 'Package', 'Week', 'Week end', 'Week end (Persian)', 'Plan', 'Actual', 'SPI', 'Basis'],
                   [[I.s(v) for v in r] for r in spi]))
    mp = db.query("SELECT CONVERT(varchar(10), [Date], 23), Contractor, CAST(SUM(Headcount) AS varchar(30)) FROM cache.Manpower "
                  "WHERE [Date] > DATEADD(day, -90, (SELECT MAX([Date]) FROM cache.Manpower)) GROUP BY [Date], Contractor ORDER BY 1 DESC, 2")
    sheets.append(('Manpower (90 days)', ['Day', 'Contractor', 'Headcount'], [[I.s(v) for v in r] for r in mp]))
    log('6 month plan ...')
    try:
        wk, rows = I.sixm_tracking(2000)
        sheets.append(('6M tracking', ['Activity ID', 'Activity', 'Unit', 'Discipline', 'Tag', 'Plan', 'Actual', 'SPI', 'Plan finish', '6M plan week'],
                       [x[:5] + [f(x[5]), f(x[6]), f(x[7]), x[8], wk] for x in rows]))
    except Exception as e:
        sheets.append(('6M tracking', ['Note'], [[f'not available: {e}'[:200]]]))
    log('MOM actions ...')
    try:
        from ppc import features as F
        acts = F.actions('open')
        sheets.append(('MOM open actions', ['Meeting', 'Meeting date', 'Party', 'Section', 'Item', 'Description', 'Responsible', 'Due', 'Due (as written)', 'Note', 'File'],
                       [[I.s(a[12]), I.s(a[11]), I.s(a[13]), I.s(a[8]), I.s(a[9]), I.s(a[10]), I.s(a[7]), I.s(a[3]), I.s(a[4]), I.s(a[16]), I.s(a[15])] for a in acts]))
    except Exception as e:
        sheets.append(('MOM open actions', ['Note'], [[f'not available: {e}'[:200]]]))
    log('invoices ...')
    try:
        inv = db.query("SELECT InvoiceNo, Package, WPANo, CONVERT(varchar(10), PeriodFrom, 23), CONVERT(varchar(10), PeriodTo, 23), Sheet, Lines, "
                       "CASE WHEN IsFinal = 1 THEN 'final' ELSE '' END, CASE WHEN IsSent = 1 THEN 'sent' ELSE '' END, FileName, Path FROM inv.vInvoiceLatest "
                       "ORDER BY InvoiceNo DESC, Package, Sheet")
        sheets.append(('Invoices (latest)', ['Invoice', 'Package', 'WPA', 'Period from', 'Period to', 'Sheet', 'Lines', 'Final', 'Sent', 'File', 'Path'],
                       [[I.s(v) for v in r] for r in inv]))
    except Exception as e:
        sheets.append(('Invoices (latest)', ['Note'], [[f'not available: {e}'[:200]]]))
    log('writing the workbook ...')
    T.rows_to_xlsx_multi(path, sheets)
    return path


# ------------------------------------------------------------------ 28 monthly PowerPoint
def _rgb(c):
    return f'<a:solidFill><a:srgbClr val="{c}"/></a:solidFill>'


class Deck:
    def __init__(self):
        self.slides = []
        self.sp = []
        self.nid = 2

    def _id(self):
        self.nid += 1
        return self.nid

    def new(self):
        if self.sp:
            self.slides.append(self.sp)
        self.sp, self.nid = [], 2

    def text(self, x, y, w, h, paras, fill=None, line=None, anchor='t', geom='rect', inset=91440):
        """paras: [(text, size_pt, color, bold, align)] or a str"""
        if isinstance(paras, str):
            paras = [(paras, 14, '222222', False, 'l')]
        body = ''
        for t, sz, col, bold, al in paras:
            rtl = any('؀' <= ch <= 'ۿ' for ch in t)
            body += (f'<a:p><a:pPr algn="{"r" if rtl and al == "l" else al}"{" rtl=\"1\"" if rtl else ""}/><a:r><a:rPr lang="{"fa-IR" if rtl else "en-US"}" sz="{int(sz * 100)}" b="{1 if bold else 0}" dirty="0">'
                     f'{_rgb(col)}<a:latin typeface="Segoe UI"/><a:cs typeface="Vazirmatn"/></a:rPr><a:t>{escape(t)}</a:t></a:r></a:p>')
        body = body or '<a:p><a:endParaRPr lang="en-US"/></a:p>'
        i = self._id()
        self.sp.append(f'<p:sp><p:nvSpPr><p:cNvPr id="{i}" name="Shape {i}"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr><p:spPr><a:xfrm><a:off x="{int(x)}" y="{int(y)}"/>'
                       f'<a:ext cx="{int(w)}" cy="{int(h)}"/></a:xfrm><a:prstGeom prst="{geom}"><a:avLst/></a:prstGeom>{_rgb(fill) if fill else "<a:noFill/>"}'
                       f'{f"<a:ln w=\"9525\">{_rgb(line)}</a:ln>" if line else "<a:ln><a:noFill/></a:ln>"}</p:spPr>'
                       f'<p:txBody><a:bodyPr wrap="square" lIns="{inset}" rIns="{inset}" tIns="45720" bIns="45720" anchor="{anchor}"><a:normAutofit/></a:bodyPr><a:lstStyle/>{body}</p:txBody></p:sp>')

    def rect(self, x, y, w, h, fill, line=None):
        self.text(x, y, w, h, [], fill, line)

    def path(self, x, y, w, h, pts, color, width_pt=2, dash=None, closed=False, fill=None):
        """polyline in the box (x, y, w, h); pts in 0..1 box coordinates (y down)"""
        if len(pts) < 2:
            return
        W, H = 100000, 100000
        cmd = f'<a:moveTo><a:pt x="{int(pts[0][0] * W)}" y="{int(pts[0][1] * H)}"/></a:moveTo>' + ''.join(
            f'<a:lnTo><a:pt x="{int(px * W)}" y="{int(py * H)}"/></a:lnTo>' for px, py in pts[1:]) + ('<a:close/>' if closed else '')
        i = self._id()
        self.sp.append(f'<p:sp><p:nvSpPr><p:cNvPr id="{i}" name="Line {i}"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr><p:spPr><a:xfrm><a:off x="{int(x)}" y="{int(y)}"/>'
                       f'<a:ext cx="{int(w)}" cy="{int(h)}"/></a:xfrm><a:custGeom><a:avLst/><a:gdLst/><a:ahLst/><a:cxnLst/><a:rect l="0" t="0" r="r" b="b"/>'
                       f'<a:pathLst><a:path w="{W}" h="{H}">{cmd}</a:path></a:pathLst></a:custGeom>{_rgb(fill) if fill else "<a:noFill/>"}'
                       f'<a:ln w="{int(width_pt * EMU)}" cap="rnd">{_rgb(color)}{f"<a:prstDash val=\"{dash}\"/>" if dash else ""}<a:round/></a:ln></p:spPr>'
                       '<p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:endParaRPr lang="en-US"/></a:p></p:txBody></p:sp>')

    def table(self, x, y, w, cols, rows, widths=None, size=10, head=TEAL, row_h=280000, colors=None):
        widths = widths or [1] * len(cols)
        tot = sum(widths)
        cw = [int(w * k / tot) for k in widths]

        def cell(t, bold=False, col='222222', fill=None, al='l'):
            t = str(t)
            rtl = any('؀' <= ch <= 'ۿ' for ch in t)
            return (f'<a:tc><a:txBody><a:bodyPr/><a:lstStyle/><a:p><a:pPr algn="{"r" if rtl else al}"/><a:r><a:rPr lang="en-US" sz="{size * 100}" b="{1 if bold else 0}" dirty="0">'
                    f'{_rgb(col)}<a:latin typeface="Segoe UI"/><a:cs typeface="Vazirmatn"/></a:rPr><a:t>{escape(t)}</a:t></a:r></a:p></a:txBody>'
                    f'<a:tcPr marL="54000" marR="54000" marT="27000" marB="27000" anchor="ctr">'
                    f'<a:lnL w="0"><a:noFill/></a:lnL><a:lnR w="0"><a:noFill/></a:lnR><a:lnT w="0"><a:noFill/></a:lnT>'
                    f'<a:lnB w="6350">{_rgb("D5DDE3")}</a:lnB>{_rgb(fill) if fill else "<a:noFill/>"}</a:tcPr></a:tc>')
        num = lambda t: str(t).replace('%', '').replace(',', '').replace('.', '', 1).lstrip('+-').isdigit()
        xml = f'<a:tr h="{row_h}">' + ''.join(cell(c, True, 'FFFFFF', head) for c in cols) + '</a:tr>'
        for n_, r in enumerate(rows):
            fl = 'F2F6F8' if n_ % 2 else None
            xml += f'<a:tr h="{row_h}">' + ''.join(
                cell(v, False, (colors or {}).get((n_, k), '222222'), fl, 'r' if num(v) else 'l') for k, v in enumerate(r)) + '</a:tr>'
        i = self._id()
        self.sp.append(f'<p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="{i}" name="Table {i}"/><p:cNvGraphicFramePr><a:graphicFrameLocks noGrp="1"/></p:cNvGraphicFramePr><p:nvPr/></p:nvGraphicFramePr>'
                       f'<p:xfrm><a:off x="{int(x)}" y="{int(y)}"/><a:ext cx="{sum(cw)}" cy="{row_h * (len(rows) + 1)}"/></p:xfrm><a:graphic>'
                       '<a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/table"><a:tbl><a:tblPr firstRow="1" bandRow="1"/><a:tblGrid>'
                       + ''.join(f'<a:gridCol w="{c}"/>' for c in cw) + f'</a:tblGrid>{xml}</a:tbl></a:graphicData></a:graphic></p:graphicFrame>')

    def frame(self, title, sub=''):
        """the standard slide: title bar, orange rule, footer"""
        self.new()
        self.text(457200, 250000, SW - 914400, 560000, [(title, 26, TEAL, True, 'l')], anchor='b')
        if sub:
            self.text(457200, 790000, SW - 914400, 330000, [(sub, 12, GREY, False, 'l')])
        self.rect(457200, 1130000, SW - 914400, 38100, ORANGE)
        self.text(457200, SH - 420000, SW - 914400, 300000, [(self.footer, 9, '8A949C', False, 'l')])

    def save(self, path, title='PPC report'):
        self.new()
        n = len(self.slides)
        ct = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
              '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
              '<Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>'
              '<Override PartName="/ppt/theme/theme1.xml" ContentType="application/vnd.openxmlformats-officedocument.theme+xml"/>'
              '<Override PartName="/ppt/slideMasters/slideMaster1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"/>'
              '<Override PartName="/ppt/slideLayouts/slideLayout1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>'
              '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
              '<Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>'
              + ''.join(f'<Override PartName="/ppt/slides/slide{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>'
                        for i in range(1, n + 1)) + '</Types>')
        R = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
        rels = lambda items: ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                              + ''.join(f'<Relationship Id="{i}" Type="{t}" Target="{g}"/>' for i, t, g in items) + '</Relationships>')
        NS = ('xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
              'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"')
        tree0 = ('<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/>'
                 '<a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>')
        pres = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><p:presentation {NS} saveSubsetFonts="1"><p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rIdM"/>'
                '</p:sldMasterIdLst><p:sldIdLst>' + ''.join(f'<p:sldId id="{256 + i}" r:id="rId{i}"/>' for i in range(1, n + 1)) +
                f'</p:sldIdLst><p:sldSz cx="{SW}" cy="{SH}"/><p:notesSz cx="6858000" cy="9144000"/><p:defaultTextStyle><a:defPPr><a:defRPr lang="en-US"/></a:defPPr>'
                '</p:defaultTextStyle></p:presentation>')
        master = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><p:sldMaster {NS}><p:cSld><p:bg><p:bgPr>{_rgb("FFFFFF")}<a:effectLst/></p:bgPr></p:bg>'
                  f'<p:spTree>{tree0}</p:spTree></p:cSld><p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" accent3="accent3" '
                  'accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/><p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/>'
                  '</p:sldLayoutIdLst><p:txStyles><p:titleStyle><a:lvl1pPr><a:defRPr sz="2800"/></a:lvl1pPr></p:titleStyle><p:bodyStyle><a:lvl1pPr><a:defRPr sz="1800"/>'
                  '</a:lvl1pPr></p:bodyStyle><p:otherStyle><a:defPPr><a:defRPr/></a:defPPr></p:otherStyle></p:txStyles></p:sldMaster>')
        layout = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><p:sldLayout {NS} type="blank" preserve="1"><p:cSld name="Blank"><p:spTree>{tree0}</p:spTree>'
                  '</p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sldLayout>')
        theme = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" name="Soleh Iran"><a:themeElements>'
                 '<a:clrScheme name="Soleh Iran"><a:dk1><a:srgbClr val="222222"/></a:dk1><a:lt1><a:srgbClr val="FFFFFF"/></a:lt1><a:dk2><a:srgbClr val="1F6F8B"/></a:dk2>'
                 '<a:lt2><a:srgbClr val="EEF2F5"/></a:lt2><a:accent1><a:srgbClr val="1F6F8B"/></a:accent1><a:accent2><a:srgbClr val="E8542B"/></a:accent2>'
                 '<a:accent3><a:srgbClr val="2E9E4F"/></a:accent3><a:accent4><a:srgbClr val="7A5CC4"/></a:accent4><a:accent5><a:srgbClr val="C98A00"/></a:accent5>'
                 '<a:accent6><a:srgbClr val="5B6770"/></a:accent6><a:hlink><a:srgbClr val="1F6F8B"/></a:hlink><a:folHlink><a:srgbClr val="7A5CC4"/></a:folHlink></a:clrScheme>'
                 '<a:fontScheme name="Soleh Iran"><a:majorFont><a:latin typeface="Segoe UI"/><a:ea typeface=""/><a:cs typeface="Vazirmatn"/></a:majorFont>'
                 '<a:minorFont><a:latin typeface="Segoe UI"/><a:ea typeface=""/><a:cs typeface="Vazirmatn"/></a:minorFont></a:fontScheme>'
                 '<a:fmtScheme name="Office"><a:fillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
                 '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:fillStyleLst><a:lnStyleLst><a:ln w="6350"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln>'
                 '<a:ln w="12700"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln><a:ln w="19050"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln>'
                 '</a:lnStyleLst><a:effectStyleLst><a:effectStyle><a:effectLst/></a:effectStyle><a:effectStyle><a:effectLst/></a:effectStyle><a:effectStyle><a:effectLst/>'
                 '</a:effectStyle></a:effectStyleLst><a:bgFillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
                 '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:bgFillStyleLst></a:fmtScheme></a:themeElements></a:theme>')
        now = dt.datetime.utcnow().strftime('%Y-%m-%dT%H:%M:%SZ')
        core = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
                'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
                f'<dc:title>{escape(title)}</dc:title><dc:creator>Soleh Iran</dc:creator>'
                f'<dcterms:created xsi:type="dcterms:W3CDTF">{now}</dcterms:created><dcterms:modified xsi:type="dcterms:W3CDTF">{now}</dcterms:modified></cp:coreProperties>')
        app = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">'
               f'<Application>PMS MANAGER Importer</Application><Slides>{n}</Slides></Properties>')
        tmp = path + '.part'
        with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED) as z:
            z.writestr('[Content_Types].xml', ct)
            z.writestr('_rels/.rels', rels([('rId1', f'{R}/officeDocument', 'ppt/presentation.xml'),
                                            ('rId2', 'http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties', 'docProps/core.xml'),
                                            ('rId3', f'{R}/extended-properties', 'docProps/app.xml')]))
            z.writestr('docProps/core.xml', core)
            z.writestr('docProps/app.xml', app)
            z.writestr('ppt/presentation.xml', pres)
            z.writestr('ppt/_rels/presentation.xml.rels', rels([(f'rId{i}', f'{R}/slide', f'slides/slide{i}.xml') for i in range(1, n + 1)]
                                                               + [('rIdM', f'{R}/slideMaster', 'slideMasters/slideMaster1.xml'),
                                                                  ('rIdT', f'{R}/theme', 'theme/theme1.xml')]))
            z.writestr('ppt/theme/theme1.xml', theme)
            z.writestr('ppt/slideMasters/slideMaster1.xml', master)
            z.writestr('ppt/slideMasters/_rels/slideMaster1.xml.rels', rels([('rId1', f'{R}/slideLayout', '../slideLayouts/slideLayout1.xml'),
                                                                             ('rId2', f'{R}/theme', '../theme/theme1.xml')]))
            z.writestr('ppt/slideLayouts/slideLayout1.xml', layout)
            z.writestr('ppt/slideLayouts/_rels/slideLayout1.xml.rels', rels([('rId1', f'{R}/slideMaster', '../slideMasters/slideMaster1.xml')]))
            for i, sp in enumerate(self.slides, 1):
                z.writestr(f'ppt/slides/slide{i}.xml', f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><p:sld {NS}><p:cSld><p:spTree>{tree0}{"".join(sp)}'
                           '</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>')
                z.writestr(f'ppt/slides/_rels/slide{i}.xml.rels', rels([('rId1', f'{R}/slideLayout', '../slideLayouts/slideLayout1.xml')]))
        os.replace(tmp, path)
        return path


def _kpi(dk, x, y, w, h, title, value, sub, col):
    dk.rect(x, y, w, h, 'F4F7F9', 'DFE5EA')
    dk.rect(x, y, 57150, h, col)
    dk.text(x + 120000, y + 60000, w - 160000, 300000, [(title.upper(), 10, '6B7680', True, 'l')])
    dk.text(x + 120000, y + 330000, w - 160000, 520000, [(value, 26, col, True, 'l')])
    if sub:
        dk.text(x + 120000, y + 860000, w - 160000, 300000, [(sub, 10, '6B7680', False, 'l')])


def _scurve(dk, d, x, y, w, h):
    fc = d['fc']
    rows = fc['curve'] if fc else []
    if len(rows) < 2:
        dk.text(x, y, w, h, [('no S-curve data', 14, GREY, False, 'ctr')], anchor='ctr')
        return
    L, B = 600000, 380000
    px, py, pw, ph = x + L, y, w - L - 100000, h - B
    d0, d1 = rows[0][0], rows[-1][0] + dt.timedelta(days=120)
    span = max((d1 - d0).days, 1)
    import math
    ahead = {n_: fc['actual'] + r[0] * (d1 - fc['day']).days for n_, r in fc['rates'].items()} if fc.get('actual') is not None else {}
    top = max([v for r in rows for v in r[1:] if v is not None] + list(ahead.values()) + [0.01])
    top = min(1.0, math.ceil((top + 0.02) / 0.05) * 0.05)
    for g in range(6):
        yy = py + ph * (1 - g / 5)
        dk.path(px, yy, pw, 12700, [(0, 0), (1, 0)], 'DCE3E8', 0.75)
        dk.text(x, yy - 130000, L - 60000, 260000, [(f'{top * g / 5:.0%}', 10, '777777', False, 'r')], anchor='ctr', inset=0)
    for yr in range(d0.year, d1.year + 1):
        for mo in (1, 7):
            m = dt.date(yr, mo, 1)
            if d0 <= m <= d1:
                xx = px + pw * (m - d0).days / span
                dk.path(xx, py + ph, 12700, 60000, [(0, 0), (0, 1)], '999999', 0.75)
                dk.text(xx - 450000, py + ph + 60000, 900000, 300000, [(m.strftime('%b %Y'), 9, '777777', False, 'ctr')], inset=0)
    XY = lambda dd, v: ((dd - d0).days / span, 1 - max(0.0, min(1.0, (v or 0) / top)))
    plan = [XY(dd, p) for dd, p, a in rows if p is not None]
    act = [XY(dd, a) for dd, p, a in rows if a is not None]
    dk.path(px, py, pw, ph, plan, TEAL, 2.25)
    dk.path(px, py, pw, ph, act, ORANGE, 3)
    today = dt.date.today()
    if d0 <= today <= d1:
        xx = px + pw * (today - d0).days / span
        dk.path(xx, py, 12700, ph, [(0, 0), (0, 1)], 'B58900', 1, 'dash')
    for n_, col in ((30, '7A5CC4'), (90, '2E9E4F'), (180, '5B6770')):
        if n_ in ahead:
            dk.path(px, py, pw, ph, [XY(fc['day'], fc['actual']), XY(d1, ahead[n_])], col, 1.5, 'dash')
    dk.path(px + 150000, py + 120000, 300000, 12700, [(0, 0), (1, 0)], TEAL, 2.25)
    dk.text(px + 480000, py, 1400000, 260000, [('baseline plan', 10, '444444', False, 'l')], anchor='ctr', inset=0)
    dk.path(px + 1850000, py + 120000, 300000, 12700, [(0, 0), (1, 0)], ORANGE, 3)
    dk.text(px + 2180000, py, 1000000, 260000, [('actual', 10, '444444', False, 'l')], anchor='ctr', inset=0)
    for k_, (n_, col) in enumerate(((30, '7A5CC4'), (90, '2E9E4F'), (180, '5B6770'))):
        dk.path(px + 3000000 + k_ * 1900000, py + 120000, 300000, 12700, [(0, 0), (1, 0)], col, 1.5, 'dash')
        dk.text(px + 3330000 + k_ * 1900000, py, 1550000, 260000, [(f'at the {n_}-day pace', 10, '444444', False, 'l')], anchor='ctr', inset=0)
    if fc.get('actual') is not None:
        ax, ay = XY(fc['day'], fc['actual'])
        dk.text(px + pw * ax - 2400000, py + ph * ay - 380000, 2350000, 300000,
                [(f'actual {fc["actual"]:.2%}' + (f'  plan {fc["plan"]:.2%}' if fc.get('plan') is not None else ''), 11, '222222', True, 'r')], inset=0)


def monthly_pptx(path, d=None):
    d = d or collect()
    b, fc, mo = d['b'], d['fc'], d['month']
    day = b.get('day') or ''
    today = dt.date.today()
    dk = Deck()
    dk.footer = f'Abadan Refinery Phase 2-2  ·  monthly progress report  ·  data date {day} ({T.jalali(day)})  ·  Soleh Iran'
    # 1 title
    dk.new()
    dk.rect(0, 0, SW, SH, '1F6F8B')
    dk.rect(0, 4300000, SW, 76200, ORANGE)
    jm = T.jalali(today)
    dk.text(800000, 1500000, SW - 1600000, 900000, [('Abadan Refinery Upgrading Project - Phase 2-2', 32, 'FFFFFF', True, 'l')], anchor='b')
    dk.text(800000, 2450000, SW - 1600000, 600000, [('Monthly progress report for management', 22, 'D7EEF5', False, 'l')])
    dk.text(800000, 3100000, SW - 1600000, 500000, [('گزارش ماهانه پیشرفت پروژه - مدیریت', 20, 'D7EEF5', False, 'l')])
    dk.text(800000, 4550000, SW - 1600000, 900000, [(f'{today:%B %Y}  ·  {jm[:7]}', 18, 'FFFFFF', True, 'l'),
                                                     (f'data date {day} ({T.jalali(day)})  ·  made {dt.datetime.now():%Y-%m-%d %H:%M}', 12, 'D7EEF5', False, 'l')])
    dk.text(800000, SH - 700000, SW - 1600000, 400000, [('Soleh Iran', 12, 'D7EEF5', False, 'l')])
    # 2 KPIs + attention
    dk.frame('Key figures', f'data date {day} ({T.jalali(day)})')
    a, p = b.get('actual'), b.get('plan')
    gap = (a - p) if a is not None and p is not None else None
    W4 = (SW - 914400 - 3 * 150000) / 4
    k = [('Actual', pct(a), 'project progress', ORANGE), ('Plan', pct(p), f'gap {gap:+.2%}' if gap is not None else '', TEAL),
         ('Last 30 days', pct(mo['actual']) if mo else '-', (f'plan {pct(mo["plan"])}' if mo and mo.get('plan') is not None else ''), GREEN),
         ('SPI', f'{a / p:.2f}' if a is not None and p else '-', 'actual / plan', '7A5CC4'),
         ('Manpower', f'{b["mp"]:,.0f}' if b.get('mp') else '-', f'week before {b["mp_avg"]:,.0f}' if b.get('mp_avg') else '', '7A5CC4'),
         ('Plan finish', T.jalali(fc['plan_finish']) if fc else '-', fc['plan_finish'].isoformat() if fc else '', TEAL)]
    r90 = fc['rates'].get(90) if fc else None
    k.append(('Finish at 90-day pace', (T.jalali(r90[1]) if r90[1] else 'never') if r90 else '-', f'{r90[0] * 7:.2%} / week' if r90 else '', RED if r90 and (not r90[1] or r90[1] > fc['plan_finish']) else GREEN))
    k.append(('Needed per week', f'{fc["needed_rate"] * 7:.2%}' if fc else '-', 'to finish on plan', RED))
    for i, (t, v, s, c) in enumerate(k):
        _kpi(dk, 457200 + (i % 4) * (W4 + 150000), 1350000 + (i // 4) * 1350000, W4, 1200000, t, v, s, c)
    al = b.get('alerts', [])[:6]
    col = {'red': RED, 'amber': 'A05A00', 'green': GREEN}
    dk.text(457200, 4130000, SW - 914400, 1900000, [('Attention', 14, TEAL, True, 'l')] + [('●  ' + t, 11, col.get(lv, '222222'), False, 'l') for lv, t in al])
    # 3 S-curve
    fin = ''
    if fc:
        fin = '   ·   '.join(f'{n_}-day pace: {T.jalali(x[1]) if x[1] else "never"}' for n_, x in sorted(fc['rates'].items())) + f'   ·   plan finish {T.jalali(fc["plan_finish"])}'
    dk.frame('Project S-curve', fin)
    _scurve(dk, d, 457200, 1350000, SW - 914400, SH - 1350000 - 560000)
    # 4 units
    units = [[u[0], u[1][:48], pct(u[2]), pct(u[3]), (f'{(f(u[3]) or 0) - (f(u[2]) or 0):+.2%}' if f(u[2]) is not None else '')] for u in d['units']]
    for part in range(0, max(len(units), 1), 16):
        rows = units[part:part + 16]
        colors = {(n_, 4): (RED if r[4].startswith('-') else GREEN) for n_, r in enumerate(rows) if r[4]}
        dk.frame('Progress by unit' + (' (continued)' if part else ''), 'weighted plan and actual of each unit (level 3)')
        dk.table(457200, 1350000, SW - 914400, ['Unit', 'Name', 'Plan', 'Actual', 'Variance'], rows, [1.2, 5, 1.2, 1.2, 1.2], 11, colors=colors)
    # 5 disciplines
    disc = [[x[0], pct(x[1]), pct(x[2]), (f'{(f(x[2]) or 0) - (f(x[1]) or 0):+.2%}' if f(x[1]) is not None else ''),
             f'{f(x[3]):.4%}' if f(x[3]) is not None else ''] for x in d['disc']][:16]
    dk.frame('Progress by discipline', 'weighted; last 7 days = progress gained by the discipline in the last 7 days (weighted)')
    dk.table(457200, 1350000, SW - 914400, ['Discipline', 'Plan', 'Actual', 'Variance', 'Last 7 days'], disc, [4, 1.3, 1.3, 1.3, 1.3], 11,
             colors={(n_, 3): (RED if r[3].startswith('-') else GREEN) for n_, r in enumerate(disc) if r[3]})
    # 6 delays
    dl = [[x[0], x[1][:55], x[2], x[3], x[4], pct(x[5]), x[6]] for x in d['delays']][:14]
    dk.frame('Top delays', 'activities most behind their plan (weighted variance)')
    dk.table(457200, 1350000, SW - 914400, ['Activity ID', 'Activity', 'Unit', 'Contractor', 'Plan finish', 'Actual', 'Days late'], dl,
             [2.2, 5, 0.9, 1.6, 1.3, 1, 1], 10, row_h=300000)
    # 7 contractors
    spi = [[c, pkg, f'{f(s_):.2f}' if f(s_) is not None else '-', f'{f(pv):.2f}' if f(pv) is not None else '-'] for c, pkg, s_, pv in b.get('spi', [])]
    colors = {}
    for n_, r in enumerate(spi):
        x = f(r[2]) if r[2] != '-' else None
        if x is not None:
            colors[(n_, 2)] = GREEN if x >= 0.95 else 'C98A00' if x >= 0.8 else RED
    mpd = {}
    last = d['mp'][0][0] if d['mp'] else None
    for dd, c, h in d['mp']:
        if dd == last:
            mpd[c] = h
    dk.frame('Contractors', 'weekly SPI (newest week, the week before) and manpower on the last day' + (f' ({last})' if last else ''))
    half = (SW - 914400 - 300000) / 2
    dk.table(457200, 1350000, half, ['Contractor', 'Package', 'SPI', 'Week before'], spi, [2, 2, 1, 1.2], 12, row_h=340000, colors=colors)
    dk.table(457200 + half + 300000, 1350000, half, ['Contractor', 'Manpower'], [[c, f'{f(h):,.0f}'] for c, h in sorted(mpd.items(), key=lambda x: -(f(x[1]) or 0))]
             + ([['Total', f'{sum(f(h) or 0 for h in mpd.values()):,.0f}']] if mpd else []), [2, 1], 12, row_h=340000)
    return dk.save(path, f'PPC monthly report {today:%Y-%m}')


# ------------------------------------------------------------------ UI (menu Reports)
def _app_bg(app, fn, done):
    import docs_ui as U
    U.bg(app, fn, done)


def show_brief(app, parent=None):
    """the Persian one-page summary in a window, already copied to the clipboard"""
    import docs_ui as U
    import extras as X
    w = U.Window(parent or app, 'Persian summary', '760x720')
    w.header('📋 Persian summary', 'one page for WhatsApp / e-mail - copied to the clipboard')
    bar = U.tk.Frame(w, bg=w.BG)
    bar.pack(fill='x', padx=12)
    txt = w.textbox(w)
    U.ttk.Button(bar, text='Copy', command=lambda: copy(txt.get('1.0', 'end').strip())).pack(side='right')
    U.ttk.Button(bar, text='↻', width=3, command=lambda: load()).pack(side='right', padx=6)
    txt.pack(fill='both', expand=True, padx=12, pady=8)

    def copy(t):
        try:
            app.clipboard_clear()
            app.clipboard_append(t)
            X.toast(app, 'Persian summary copied - paste it in WhatsApp or the e-mail', ms=2500)
        except Exception:
            pass

    def show(t):
        txt.delete('1.0', 'end')
        if isinstance(t, Exception):
            txt.insert('end', f'{type(t).__name__}: {t}')
            return
        txt.insert('end', t, ('rtl',))
        copy(t)

    def load():
        txt.delete('1.0', 'end')
        txt.insert('end', '...')
        U.bg(w, brief_fa, show)
    load()
    return w


def ask_pptx(app):
    from tkinter import filedialog, messagebox
    import extras as X
    p = filedialog.asksaveasfilename(parent=app, defaultextension='.pptx', initialfile=f'PPC monthly report {dt.date.today():%Y-%m}.pptx',
                                     filetypes=[('PowerPoint', '*.pptx')])
    if not p:
        return
    X.toast(app, 'Making the monthly PowerPoint ...', ms=2500)
    _app_bg(app, lambda: monthly_pptx(p), lambda r: messagebox.showerror('Monthly PowerPoint', str(r)[:400], parent=app)
            if isinstance(r, Exception) else (X.toast(app, f'Saved:\n{r}', X.GREEN, 4000), os.startfile(r)))


def ask_export_all(app):
    from tkinter import filedialog, messagebox
    import extras as X
    p = filedialog.asksaveasfilename(parent=app, defaultextension='.xlsx', initialfile=f'PPC everything {dt.date.today()}.xlsx',
                                     filetypes=[('Excel', '*.xlsx')])
    if not p:
        return
    X.toast(app, 'Exporting everything ...', ms=2500)
    _app_bg(app, lambda: export_all(p), lambda r: messagebox.showerror('Export everything', str(r)[:400], parent=app)
            if isinstance(r, Exception) else (X.toast(app, f'Saved:\n{r}', X.GREEN, 4000), os.startfile(r)))


def add_menu(app, menubar):
    import tkinter as tk
    import extras as X
    m = tk.Menu(menubar, tearoff=0)
    m.add_command(label='Monthly PowerPoint ...', command=lambda: ask_pptx(app))
    m.add_command(label='Export everything to Excel ...', command=lambda: ask_export_all(app))
    m.add_command(label='Persian summary (copy) ...', command=lambda: show_brief(app))
    m.add_separator()
    m.add_command(label='One-click report (web page / PDF)', command=lambda: X.report(app))
    m.add_command(label='Report (Excel) ...', command=lambda: X.report(app, 'xlsx'))
    try:     # before View / Help
        idx = next((i for i in range(menubar.index('end') + 1) if menubar.type(i) == 'cascade' and menubar.entrycget(i, 'label') in ('View', 'نما')), None)
    except Exception:
        idx = None
    if idx is None:
        menubar.add_cascade(label='Reports', menu=m)
    else:
        menubar.insert_cascade(idx, label='Reports', menu=m)
    return m

'use strict';
/* Persian / English. The English text of the app is the key: every text node and title / placeholder that matches a
   phrase below is shown in Persian when the language is Persian; the page is switched back by restoring the saved original. */

const FA = {
  // navigation
  'Dashboard': 'داشبورد', 'PMS Overall': 'PMS کلی', 'Contractors PMS': 'PMS پیمانکاران', 'Concrete · Piling · Steel': 'بتن · شمع‌کوبی · اسکلت فلزی',
  'Manpower': 'نیروی انسانی', 'Machinery': 'ماشین‌آلات', 'Compare two days': 'مقایسه دو روز', 'MOM & Letters': 'صورتجلسه و نامه‌ها', 'Contractor PDFs': 'PDF گزارش پیمانکاران',
  'Overview': 'نمای کلی', 'PMS': 'PMS', 'Site quantities': 'مقادیر کارگاه', 'Resources': 'منابع', 'Analysis': 'تحلیل', 'Documents': 'اسناد', 'Administration': 'مدیریت',
  'Users & passwords': 'کاربران و رمزها', 'Access log': 'لاگ دسترسی', 'Reports & ideas': 'گزارش خطا و پیشنهاد',
  // header
  'Whole project': 'کل پروژه', 'Whole': 'کل', 'Farjod': 'فرجود', 'Ehdas': 'احداث', 'Soleh': 'صالح', 'Unit': 'یونیت', 'All units': 'همه یونیت‌ها',
  '⟲ Clear filters · all data': '⟲ پاک کردن فیلترها · همه داده‌ها', '⚙ Settings': '⚙ تنظیمات', 'Settings': 'تنظیمات', 'Theme': 'تم', 'About': 'درباره', '◐ Theme': '◐ تم', 'ℹ About': 'ℹ درباره',
  'Search everything ...  (Ctrl+K)': 'جستجوی همه چیز ...  (Ctrl+K)', 'Sign out': 'خروج', 'Change password': 'تغییر رمز',
  // common
  'Close': 'بستن', 'Cancel': 'انصراف', 'Save': 'ذخیره', 'Send': 'ارسال', 'Apply': 'اعمال', 'Clear': 'پاک', 'Today': 'امروز', 'Yesterday': 'دیروز', 'Loading from the PPC database ...': 'در حال خواندن از دیتابیس ...',
  '⇩ Excel (CSV)': '⇩ اکسل (CSV)', 'Expand all': 'باز کردن همه', '⇤ Back columns': '⇤ ستون‌های پشتی', 'Total': 'جمع', 'Remark': 'توضیحات', 'Contractor': 'پیمانکار', 'Date': 'تاریخ',
  'All': 'همه', 'Open': 'باز', 'Done': 'انجام‌شده', 'Overdue': 'عقب‌افتاده', 'Documents ': 'اسناد',
  // quantities
  'Quantities for the picked dates': 'مقادیر در بازه انتخاب‌شده', 'Daily log · who did what': 'گزارش روزانه · چه کسی چه کرد',
  'Estimate': 'برآورد', 'Done that day': 'انجام‌شده همان روز', 'Done up to the date': 'انجام‌شده تا امروز', 'Remain': 'باقی‌مانده', 'Done in the dates': 'انجام‌شده در بازه',
  'Done on the last day': 'انجام‌شده در آخرین روز', 'Category': 'دسته', 'Tag': 'تگ', 'Item / side': 'آیتم / سمت', '% done': '% انجام', 'DWG Received': 'نقشه دریافتی', 'Material Received': 'مصالح دریافتی', 'Front': 'جبهه کاری',
  'Up to now': 'تا امروز', 'Entered in': 'ثبت در فایل', 'Loaded (time stamp)': 'زمان بارگذاری', 'Done so far': 'انجام‌شده تاکنون',
  'only tags with work in these dates': 'فقط تگ‌های دارای کار در این بازه', 'Concrete Pouring': 'بتن‌ریزی', 'Piling': 'شمع‌کوبی', 'Steel Structure': 'اسکلت فلزی',
  'Totals of every column': 'جمع هر ستون',
  // pms
  'Activity': 'فعالیت', 'Activity ID': 'شناسه فعالیت', 'Discipline': 'دیسیپلین', 'Actual · up to now': 'واقعی · تا امروز', 'Plan · up to now': 'برنامه · تا امروز', 'Variance': 'انحراف', 'Plan': 'برنامه', 'Actual': 'واقعی',
  'Up to Last': 'تا دیروز', 'Up to Now': 'تا امروز', 'Variance%': 'انحراف%', 'All disciplines': 'همه دیسیپلین‌ها', 'only progress today': 'فقط پیشرفت امروز', 'only work today': 'فقط کار امروز',
  // resources
  'Whole / Direct-Indirect': 'کل / مستقیم-غیرمستقیم', 'Job titles': 'عناوین شغلی', 'Whole work': 'کل کار', 'Direct / Indirect': 'مستقیم / غیرمستقیم', 'Average / day': 'میانگین روزانه', 'Man-days': 'نفر-روز',
  'Day': 'روز', 'Night': 'شب', 'Present': 'حاضر', 'Rest': 'استراحت', 'Local': 'بومی', 'Non-local': 'غیربومی', 'Direct': 'مستقیم', 'Indirect': 'غیرمستقیم', 'By contractor': 'به تفکیک پیمانکار',
  'Job title': 'عنوان شغلی', 'include people on rest': 'با افراد در استراحت', 'Working': 'در حال کار', 'Idle': 'بیکار', 'Under repair': 'در تعمیر', 'All machines': 'همه ماشین‌ها', 'Machine': 'ماشین',
  'By contractor (as in the PMS sheet)': 'به تفکیک پیمانکار (مثل شیت PMS)', 'Per day': 'روزانه', 'Machine-days': 'ماشین-روز',
  // login / admin
  'Sign in': 'ورود', 'Username': 'نام کاربری', 'Password': 'رمز عبور', 'New password': 'رمز جدید', 'Repeat the new password': 'تکرار رمز جدید', 'Old password': 'رمز فعلی',
  'Choose a new password': 'یک رمز جدید انتخاب کنید', 'First name': 'نام', 'Last name': 'نام خانوادگی', 'Phone': 'تلفن', 'Job': 'شغل', 'Job group': 'گروه شغلی', 'Role': 'نقش',
  '✏ Make / change': '✏ ساخت / تغییر', '👁 Who has access': '👁 چه کسانی دسترسی دارند', '+ New user': '+ کاربر جدید', '📥 Import people from Excel': '📥 ورود افراد از اکسل',
  'Active': 'فعال', 'Last sign-in': 'آخرین ورود', 'Overview ': 'نمای کلی', 'Log': 'لاگ', 'Warnings': 'هشدارها', 'Most used windows': 'پرکاربردترین پنجره‌ها', 'Everyone': 'همه',
  'Report a bug here': '🐞 گزارش خطا در این قسمت', 'Suggest something': '💡 پیشنهاد', 'Bug': 'خطا', 'Idea': 'پیشنهاد', 'Status': 'وضعیت', 'Note': 'یادداشت',
  // pdf
  'Contractor': 'پیمانکار', 'Stored': 'ذخیره در دیتابیس', 'Click a PDF to read it here.': 'برای مشاهده روی یک PDF کلیک کنید.', 'File': 'فایل', 'Size': 'حجم',
  // more
  'Plan Start': 'شروع برنامه', 'Plan Finish': 'پایان برنامه', 'Actual Start': 'شروع واقعی', 'Actual Finish': 'پایان واقعی', 'Work Package': 'بسته کاری', 'Sub Contractor': 'پیمانکار جزء',
  'Contract': 'قرارداد', 'New': 'جدید', 'Work Quantity': 'مقدار کار', 'UOM': 'واحد', 'Remain%': 'باقی‌مانده%', 'Actual%': 'واقعی%', 'Plan%': 'برنامه%', 'SPI': 'SPI', 'Var.': 'انحراف',
  'Subcon. Pro%': 'درصد پیمانکار', 'Var% (ours − contractor)': 'انحراف% (ما − پیمانکار)', 'Compare two days ': 'مقایسه دو روز', 'Change': 'تغییر', 'Weighted change': 'تغییر وزنی', 'Note ': 'یادداشت',
  'Daily jobs & values': 'کارها و مقادیر روزانه', 'Major activities of the day': 'فعالیت‌های اصلی روز', 'Top progress today': 'بیشترین پیشرفت امروز', 'Progress by unit': 'پیشرفت به تفکیک یونیت',
  'Progress by discipline': 'پیشرفت به تفکیک دیسیپلین', 'Contractors today': 'پیمانکاران امروز', 'Wrong sign-ins · last 24 h': 'ورود اشتباه · ۲۴ ساعت اخیر', 'Sign-ins · last 24 h': 'ورود · ۲۴ ساعت اخیر',
  'Accounts locked now': 'حساب‌های قفل‌شده', 'New reports / ideas': 'گزارش/پیشنهاد جدید', '📊 Most used windows': '📊 پرکاربردترین پنجره‌ها', '📜 Log': '📜 لاگ', '⚠ Warnings': '⚠ هشدارها',
  'Visits per day': 'بازدید در روز', 'Who uses the apps most': 'چه کسی بیشتر استفاده می‌کند', 'People with an account': 'افراد دارای حساب', 'Still on the first password': 'هنوز با رمز اولیه',
  'Locked now': 'قفل‌شده', 'Documents': 'اسناد', 'Action tracker': 'پیگیری اقدامات', 'Party': 'طرف', 'Type': 'نوع', 'Title': 'عنوان', 'Actions': 'اقدامات', 'Persian': 'شمسی',
  'Not doing': 'انجام نمی‌شود', 'Where (column / row)': 'محل (ستون / ردیف)', 'Text': 'متن', 'Your note': 'یادداشت شما', 'When': 'زمان', 'Who': 'چه کسی', 'Kind': 'نوع', 'Window': 'پنجره',
  'Detail': 'جزئیات', 'PC': 'کامپیوتر', 'Windows user': 'کاربر ویندوز', 'User': 'کاربر', 'App': 'برنامه', 'Both apps': 'هر دو برنامه', 'Everyone': 'همه', 'In database': 'در دیتابیس',
  'Name': 'نام', 'Username ': 'نام کاربری', 'Can open': 'دسترسی به', 'Last sign-in ': 'آخرین ورود', 'Wrong tries': 'تلاش اشتباه', 'Created': 'ساخته شد', 'Given by': 'داده‌شده توسط',
  'Save and continue': 'ذخیره و ادامه', 'Report a bug': 'گزارش خطا', 'Copy': 'کپی', 'Day ': 'روز', 'Machine type': 'نوع ماشین', 'Working (day)': 'کار (روز)', 'Working (night)': 'کار (شب)', 'Repair': 'تعمیر',
  'Manpower and machinery are reported per contractor, not per unit': 'نیروی انسانی و ماشین‌آلات به تفکیک پیمانکار گزارش می‌شوند، نه یونیت',
  // misc
  'Live · last load': 'زنده · آخرین بارگذاری', 'database not reachable': 'دیتابیس در دسترس نیست', 'Smart search: tag, unit, contractor ...': 'جستجوی هوشمند: تگ، یونیت، پیمانکار ...',
  'Words ...': 'کلمات ...', 'Search': 'جستجو',
};


/* sentences built from numbers and names: [regex, function(match...) -> Persian] */
const FAX = s => s.replace(/\d/g, d => '۰۱۲۳۴۵۶۷۸۹'[d]);
const FA_RULES = [
  [/^(\d[\d,]*) tags$/, (m, n) => `${FAX(n)} تگ`],
  [/^Total · (\d+) tags$/, (m, n) => `جمع · ${FAX(n)} تگ`],
  [/^(\d[\d,]*) rows shown of (\d[\d,]*)$/, (m, a, b) => `${FAX(a)} ردیف از ${FAX(b)}`],
  [/^(\d[\d,]*) of (\d[\d,]*) people.*$/, (m, a, b) => `${FAX(a)} نفر از ${FAX(b)}`],
  [/^(\d[\d,]*) people$/, (m, n) => `${FAX(n)} نفر`],
  [/^(\d[\d,]*)\+? PDFs · (\d[\d,]*) stored in the database$/, (m, a, b) => `${FAX(a)} فایل PDF · ${FAX(b)} در دیتابیس ذخیره شده`],
  [/^(\d[\d,]*) documents$/, (m, n) => `${FAX(n)} سند`],
  [/^(\d[\d,]*) actions$/, (m, n) => `${FAX(n)} اقدام`],
  [/^(\d[\d,]*) (\d+ )?days selected$/, (m, a) => `${FAX(a)} روز انتخاب شد`],
  [/^(\d+) days selected$/, (m, a) => `${FAX(a)} روز انتخاب شد`],
  [/^(\d+) daily files$/, (m, a) => `${FAX(a)} فایل روزانه`],
  [/^(\d+) machine types$/, (m, a) => `${FAX(a)} نوع ماشین`],
  [/^(\d+) entries$/, (m, a) => `${FAX(a)} مورد`],
  [/^(\d+) changed$/, (m, a) => `${FAX(a)} تغییر کرد`],
  [/^(\d+) forward$/, (m, a) => `${FAX(a)} پیشرفت`],
  [/^(\d+) back$/, (m, a) => `${FAX(a)} پسرفت`],
  [/^(\d+) new delays$/, (m, a) => `${FAX(a)} تأخیر جدید`],
  [/^(\d+) items with work today$/, (m, a) => `${FAX(a)} مورد دارای کار امروز`],
  [/^(\d+) activities moved.*$/, (m, a) => `${FAX(a)} فعالیت پیشرفت داشت`],
  [/^(\d+) overdue$/, (m, a) => `${FAX(a)} عقب‌افتاده`],
  [/^no data$/, () => 'بدون داده'],
  [/^nothing found$/, () => 'چیزی پیدا نشد'],
  [/^nothing here$/, () => 'چیزی نیست'],
  [/^nothing recorded yet$/, () => 'هنوز چیزی ثبت نشده'],
  [/^nobody found$/, () => 'کسی پیدا نشد'],
  [/^no PDF for these filters$/, () => 'برای این فیلترها PDF نیست'],
  [/^Live · last load (.+)$/, (m, d) => `زنده · آخرین بارگذاری ${FAX(d)}`],
  [/^last file (.+?) · loaded (.+?) by (.+)$/, (m, f, d, w) => `آخرین فایل ${f} · بارگذاری ${FAX(d)} توسط ${w}`],
  [/^Done that day by (.*)$/, (m, r) => `انجام‌شده همان روز توسط ${r}`],
  [/^Up to (.+)$/, (m, d) => `تا ${FAX(d)}`],
  [/^Added (\d+) .*$/, (m, a) => `${FAX(a)} مورد اضافه شد`],
  [/^Page: (.*)$/, (m, p) => `صفحه: ${FA[p] || p}`],
  [/^Column: (.*)$/, (m, p) => `ستون: ${FA[p] || p}`],
  [/^Row: (.*)$/, (m, p) => `ردیف: ${p}`],
  [/^Value: (.*)$/, (m, p) => `مقدار: ${FAX(p)}`],
  [/^Concrete Pouring · every tag of the sheet, in the sheet's own order · up to (.+?) \((.+?)\)(.*)$/, (m, a, b, r) => `بتن‌ریزی · همه‌ی تگ‌های شیت به ترتیب خود شیت · تا ${FAX(a)} (${b})`],
  [/^Piling · every tag of the sheet, in the sheet's own order · up to (.+?) \((.+?)\)(.*)$/, (m, a, b, r) => `شمع‌کوبی · همه‌ی تگ‌های شیت به ترتیب خود شیت · تا ${FAX(a)} (${b})`],
  [/^Steel Structure · every tag of the sheet, in the sheet's own order · up to (.+?) \((.+?)\)(.*)$/, (m, a, b, r) => `اسکلت فلزی · همه‌ی تگ‌های شیت به ترتیب خود شیت · تا ${FAX(a)} (${b})`],
  [/^Daily PMS of (.+?) \((.+?)\) · (.+)$/, (m, a, b, c) => `PMS روزانه ${FAX(a)} (${b}) · ${FA[c] || c}`],
  [/^Filters cleared · showing all the data up to (.+)$/, (m, d) => `فیلترها پاک شد · همه‌ی داده‌ها تا ${FAX(d)}`],
];
function trDyn(t) {
  for (const [re, fn] of FA_RULES) { const m = t.match(re); if (m) return fn(...m); }
  return null;
}

let _faRev = null;
const tr = s => (S.lang === 'fa' && FA[s]) || s;
const _orig = new WeakMap();

function trNode(n) {
  if (n.nodeType === 3) {
    const raw = n.nodeValue, t = raw.trim();
    if (!t) return;
    if (S.lang === 'fa') {
      const o = _orig.has(n) ? _orig.get(n) : t;
      const v = FA[o] || FA[t] || trDyn(o) || trDyn(t);
      if (v) { if (!_orig.has(n)) _orig.set(n, t); if (n.nodeValue.trim() !== v) n.nodeValue = raw.replace(t, v); }
    } else if (_orig.has(n)) { const o = _orig.get(n); if (n.nodeValue.trim() !== o) n.nodeValue = raw.replace(t, o); _orig.delete(n); }
  } else if (n.nodeType === 1) {
    if (n.tagName === 'SCRIPT' || n.tagName === 'STYLE') return;
    for (const a of ['placeholder', 'title']) {
      const v = n.getAttribute(a); if (!v) continue;
      const k = '_o_' + a;
      if (S.lang === 'fa') { const o = n[k] || v; if (FA[o]) { n[k] = o; if (v !== FA[o]) n.setAttribute(a, FA[o]); } }
      else if (n[k]) { n.setAttribute(a, n[k]); n[k] = null; }
    }
    if (n.tagName === 'OPTION' && S.lang === 'fa') { /* option text is a text node: handled above */ }
    for (const c of n.childNodes) trNode(c);
  }
}
let _trBusy = false;
const _mo = new MutationObserver(ms => {
  if (_trBusy) return;
  _trBusy = true;
  try { for (const m of ms) { if (m.type === 'childList') m.addedNodes.forEach(trNode); else if (m.type === 'characterData') trNode(m.target); else if (m.type === 'attributes') trNode(m.target); } }
  finally { _trBusy = false; }
});
function applyLang() {
  document.documentElement.lang = S.lang;
  document.documentElement.dir = S.lang === 'fa' ? 'rtl' : 'ltr';
  document.documentElement.classList.toggle('fa', S.lang === 'fa');
  _trBusy = true; try { trNode(document.body); } finally { _trBusy = false; }
  const sel = $('#langSel'); if (sel) sel.value = S.lang;
}
function initLang() {
  _mo.observe(document.body, { childList: true, subtree: true, characterData: true });
  const sel = $('#langSel');
  sel.value = S.lang;
  sel.onchange = () => { S.lang = sel.value; saveState(); applyLang(); if (window.track) track('action', 'language', S.lang); if (typeof buildNav === 'function' && S.user !== undefined) { buildNav(); buildCtr(); } render(); };
  applyLang();
}

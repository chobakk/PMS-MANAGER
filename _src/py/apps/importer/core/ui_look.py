"""Persian + dark look for the parts of the PMS MANAGER Importer that are built later (2026-11-24)

The main window translates (apply_lang) and darkens (apply_theme) its widgets once at start. Tabs that are built the
first time they are opened (✨ Insights pages, MOM & Letters, Invoices, Contractors, ...), Toplevel windows (dossiers,
search, letters, dialogs) and widgets made when data arrives were left in English / light colours. install(app) binds:
  every ttk.Notebook  <<NotebookTabChanged>>  -> retouch(the shown page)
  every Toplevel      <Map>                   -> retouch(the window)
retouch(w) = translate(w) when the language is Persian + retheme(w) when the theme is dark; both may run many times.

FA_UI: English -> Persian for the texts of extras.py (✨ Insights, search, dossiers, letters, reports, health),
docs_ui.py (document tabs) and the new report menu; merged into importer_app.FA by merge().
Matching: exact text, or the text after a leading icon / symbols, or the same text in other letter case (tile titles
are upper case). Persian labels get the Vazirmatn font (docs_ui.FA_FONT) in their own size and weight.
"""
import re
import tkinter as tk
from tkinter import ttk

FA_UI = {
    # ---- ✨ Insights pages and tabs
    'Insights': 'بینش‌ها', 'Today': 'امروز', 'All contractors vs us': 'همه پیمانکاران در برابر ما', 'Forecast': 'پیش‌بینی',
    'Productivity': 'بهره‌وری', '6M tracking': 'پیگیری برنامه ۶ ماهه', 'Remain & holds': 'باقیمانده‌ها و توقف‌ها',
    'Reports & letters': 'گزارش‌ها و نامه‌ها', 'Database health': 'سلامت پایگاه داده',
    'what needs attention - click an alert or a contractor to open it': 'چه چیزی نیاز به توجه دارد - روی هشدار یا پیمانکار کلیک کنید',
    'Refresh numbers from the reports': 'تازه‌سازی اعداد از گزارش‌ها', 'Search (Ctrl+K)': 'جستجو (Ctrl+K)',
    'One-click report': 'گزارش با یک کلیک', 'Dossier of an activity / tag ...': 'پرونده یک فعالیت / تگ ...',
    'Persian summary (copy)': 'خلاصه فارسی (کپی)', 'Persian summary (copy) ...': 'خلاصه فارسی (کپی) ...', 'Persian summary': 'خلاصه فارسی',
    'one page for WhatsApp / e-mail - copied to the clipboard': 'یک صفحه برای واتس‌اپ / ایمیل - در کلیپ‌بورد کپی شد',
    'Data date': 'تاریخ داده', 'Actual': 'واقعی', 'Plan': 'برنامه', 'Last 7 reports': '۷ گزارش اخیر', 'Manpower': 'نیروی انسانی',
    'Open MOM actions': 'اقدامات باز صورتجلسات', 'Attention': 'نیاز به توجه', 'Top delays (click for the dossier)': 'بیشترین تأخیرها (کلیک: پرونده)',
    'Contractors (double-click)': 'پیمانکاران (دوبار کلیک)', 'Favourites  ·  ↺ recently opened': 'نشان‌شده‌ها  ·  ↺ اخیراً باز شده',
    'project progress': 'پیشرفت پروژه', 'MOM actions not loaded': 'اقدامات صورتجلسات بارگذاری نشده', 'to finish on plan': 'برای پایان طبق برنامه',
    'Activity ID': 'شناسه فعالیت', 'Activity': 'فعالیت', 'Unit': 'واحد', 'Weighted variance': 'انحراف وزنی', 'Contractor': 'پیمانکار',
    'Package': 'بسته کاری', 'SPI': 'SPI', 'Week before': 'هفته قبل', 'What': 'چه', 'Name': 'نام',
    'All contractors vs our daily PMS': 'همه پیمانکاران در برابر PMS روزانه ما', 'every contractor that sent an Excel that day, by Activity ID': 'هر پیمانکاری که آن روز اکسل فرستاده، بر اساس شناسه فعالیت',
    'Compare': 'مقایسه', 'pick a day and press Compare (reads their Excel of that day for every contractor)': 'یک روز انتخاب کنید و «مقایسه» را بزنید (اکسل آن روز هر پیمانکار خوانده می‌شود)',
    'Activities': 'فعالیت‌ها', 'Same': 'یکسان', 'Differ': 'متفاوت', 'Only one side': 'فقط یک طرف', 'Note': 'یادداشت',
    'Their today': 'امروز آنها', 'Our today': 'امروز ما', 'Their cum': 'تجمعی آنها', 'Our cum': 'تجمعی ما', 'Their %': 'درصد آنها', 'Our %': 'درصد ما',
    'when does the project finish at the recent pace?': 'با سرعت اخیر، پروژه کی تمام می‌شود؟', 'Actual now': 'واقعی اکنون', 'Plan finish': 'پایان برنامه',
    'At 30-day pace': 'با سرعت ۳۰ روزه', 'At 90-day pace': 'با سرعت ۹۰ روزه', 'At 180-day pace': 'با سرعت ۱۸۰ روزه', 'Needed per week': 'لازم در هفته',
    'progress gained per 1,000 man-days (project per week; contractors over the last 4 weeks)': 'پیشرفت به ازای هر ۱۰۰۰ نفر-روز (پروژه هفتگی؛ پیمانکاران در ۴ هفته اخیر)',
    'Week': 'هفته', 'Progress gained': 'پیشرفت به‌دست‌آمده', 'Man-days': 'نفر-روز', 'Per 1,000 man-days': 'به ازای ۱۰۰۰ نفر-روز',
    'Progress (4 weeks)': 'پیشرفت (۴ هفته)', 'Man-days (4 weeks)': 'نفر-روز (۴ هفته)',
    '6 Month Plan tracking': 'پیگیری برنامه ۶ ماهه', "the newest 6M plan's activities against our daily PMS - most behind first (double-click: dossier)": 'فعالیت‌های جدیدترین برنامه ۶ ماهه در برابر PMS روزانه ما - عقب‌ترها اول (دوبار کلیک: پرونده)',
    'Discipline': 'دیسیپلین', 'Tag': 'تگ', 'Export to Excel ...': 'خروجی اکسل ...',
    'Remain & holds - this week vs last week': 'باقیمانده‌ها و توقف‌ها - این هفته در برابر هفته قبل', 'what was added, what was closed, what changed': 'چه اضافه شد، چه بسته شد، چه تغییر کرد',
    'Item': 'مورد', 'Before': 'قبل', 'Now': 'اکنون', 'not loaded': 'بارگذاری نشده',
    'size, tables, empty tables, missing days, duplicate files, backups': 'حجم، جدول‌ها، جدول‌های خالی، روزهای جاافتاده، فایل‌های تکراری، پشتیبان‌ها',
    'Back up the database now': 'پشتیبان‌گیری از پایگاه داده همین حالا', 'Main database': 'پایگاه داده اصلی', 'Contractor database': 'پایگاه داده پیمانکاران',
    'Missing days': 'روزهای جاافتاده', 'Duplicate files': 'فایل‌های تکراری', 'Last backup': 'آخرین پشتیبان', 'Schema': 'اسکیما', 'Rows': 'ردیف‌ها',
    'Tables': 'جدول‌ها', 'Newest loads': 'آخرین بارگذاری‌ها', 'Type': 'نوع', 'File': 'فایل', 'days without daily PMS': 'روز بدون PMS روزانه',
    'press Back up': 'دکمه پشتیبان را بزنید',
    'one-click report, letters to contractors, open actions for the meeting': 'گزارش با یک کلیک، نامه به پیمانکاران، اقدامات باز برای جلسه',
    'Report (web page / PDF)': 'گزارش (صفحه وب / PDF)', 'Report (Excel)': 'گزارش (اکسل)', 'Letter to a contractor': 'نامه به پیمانکار',
    'Open actions for the meeting': 'اقدامات باز برای جلسه', 'Contractor dossier': 'پرونده پیمانکار',
    'The web-page report opens in your browser: Ctrl+P → "Save as PDF" makes the PDF.': 'گزارش صفحه وب در مرورگر باز می‌شود: Ctrl+P ← «Save as PDF» فایل PDF می‌سازد.',
    'Monthly PowerPoint': 'پاورپوینت ماهانه', 'Monthly PowerPoint ...': 'پاورپوینت ماهانه ...', 'Export everything to Excel': 'خروجی همه چیز به اکسل',
    'Export everything to Excel ...': 'خروجی همه چیز به اکسل ...', 'Reports': 'گزارش‌ها', 'More': 'بیشتر',
    'One-click report (web page / PDF)': 'گزارش با یک کلیک (صفحه وب / PDF)', 'Report (Excel) ...': 'گزارش (اکسل) ...',
    'Search everything   Ctrl+K': 'جستجوی همه چیز   Ctrl+K', 'Keyboard shortcuts   F1': 'میانبرهای صفحه‌کلید   F1',
    # ---- search, dossiers, letters, help
    'Search everything': 'جستجوی همه چیز', 'activity ID, tag, letter / MOM number, file name, words inside documents, invoice lines': 'شناسه فعالیت، تگ، شماره نامه / صورتجلسه، نام فایل، کلمات داخل اسناد، ردیف‌های صورت‌وضعیت',
    'Search': 'جستجو', 'Open': 'باز کردن', 'Favourite': 'نشان کردن', 'Code / name': 'کد / نام', 'Text': 'متن',
    'type and press Enter · double-click a result to open it · ☆ = favourite': 'بنویسید و Enter بزنید · دوبار کلیک روی نتیجه آن را باز می‌کند · ☆ = نشان‌شده',
    'favourites and recently opened': 'نشان‌شده‌ها و اخیراً باز شده', 'searching ...': 'در حال جستجو ...', 'collecting ...': 'در حال جمع‌آوری ...',
    'everything about this activity / tag: progress, invoices, 6M / remain / DWG tables, documents': 'همه چیز درباره این فعالیت / تگ: پیشرفت، صورت‌وضعیت‌ها، جدول‌های ۶ ماهه / باقیمانده / نقشه، اسناد',
    'Invoice lines': 'ردیف‌های صورت‌وضعیت', 'Documents': 'اسناد', 'Daily progress': 'پیشرفت روزانه', 'Invoices': 'صورت‌وضعیت‌ها',
    '6M / remain / DWG / other tables': 'جدول‌های ۶ ماهه / باقیمانده / نقشه / سایر', 'Documents & MOM': 'اسناد و صورتجلسات',
    'Unit name': 'نام واحد', 'Plan start': 'شروع برنامه', 'Day': 'روز', 'Cumulative': 'تجمعی', 'Plan cum': 'برنامه تجمعی', 'Invoice': 'صورت‌وضعیت',
    'Sheet': 'شیت', 'Period to': 'تا تاریخ', 'This CSM': 'این دوره CSM', 'This approved': 'این دوره تأییدشده', 'Cum approved': 'تجمعی تأییدشده',
    'Table': 'جدول', 'Newest week': 'جدیدترین هفته', 'Kind': 'نوع', 'Name / text': 'نام / متن', 'Path': 'مسیر',
    'nothing found with this Activity ID / tag': 'با این شناسه فعالیت / تگ چیزی پیدا نشد',
    'weekly SPI, manpower, their own numbers, missing reports, open actions, letters': 'SPI هفتگی، نیروی انسانی، اعداد خودشان، گزارش‌های نرسیده، اقدامات باز، نامه‌ها',
    'Draft a letter (Persian) ...': 'پیش‌نویس نامه (فارسی) ...', 'Open actions to Excel ...': 'اقدامات باز به اکسل ...',
    'Weekly SPI': 'SPI هفتگی', 'Manpower (our PMS)': 'نیروی انسانی (PMS ما)', 'Their own numbers': 'اعداد خودشان', 'Missing reports (30 days)': 'گزارش‌های نرسیده (۳۰ روز)',
    'MOM & letters': 'صورتجلسات و نامه‌ها', 'Week end': 'پایان هفته', 'Headcount': 'تعداد نفرات', 'Machinery': 'ماشین‌آلات', 'Their actual %': 'درصد واقعی آنها',
    'Meeting': 'جلسه', 'Date': 'تاریخ', 'Section': 'بخش', 'Description': 'شرح', 'Responsible': 'مسئول', 'Due': 'موعد', 'No.': 'شماره',
    'a draft from missing reports and open actions - check it, then copy': 'پیش‌نویس از گزارش‌های نرسیده و اقدامات باز - بررسی کنید، سپس کپی کنید',
    'Copy': 'کپی', 'writing ...': 'در حال نوشتن ...', 'Keyboard shortcuts': 'میانبرهای صفحه‌کلید',
    "Search everything (activities, tags, documents, text inside documents, invoices, contractors' files)": 'جستجوی همه چیز (فعالیت‌ها، تگ‌ها، اسناد، متن داخل اسناد، صورت‌وضعیت‌ها، فایل‌های پیمانکاران)',
    "Add this week's new files": 'افزودن فایل‌های جدید این هفته', 'Add files': 'افزودن فایل', 'Add folder (tables + documents found by themselves)': 'افزودن پوشه (جدول‌ها و اسناد خودکار پیدا می‌شوند)',
    'Import': 'ورود', 'Preview the selected file': 'پیش‌نمایش فایل انتخاب‌شده', 'Refresh the page': 'تازه‌سازی صفحه', 'Remove from the list': 'حذف از فهرست',
    'Go to tab 1 … 9': 'رفتن به زبانه ۱ … ۹', 'Dossier of an activity / tag': 'پرونده یک فعالیت / تگ', 'This help': 'همین راهنما', 'Close a window': 'بستن پنجره',
    'Dossier': 'پرونده', 'Activity ID or tag (e.g. V-5202):': 'شناسه فعالیت یا تگ (مثلاً V-5202):', 'Letter': 'نامه',
    'Open actions (leave empty for all)': 'اقدامات باز (خالی = همه)', 'reading ...': 'در حال خواندن ...', 'not enough data': 'داده کافی نیست',
    'no 6M plan loaded': 'برنامه ۶ ماهه بارگذاری نشده', 'refreshing the numbers ...': 'در حال تازه‌سازی اعداد ...',
    'first time: copying the report numbers (a few minutes, only once) ...': 'بار اول: کپی اعداد گزارش‌ها (چند دقیقه، فقط یک بار) ...',
    'Empty tables': 'جدول‌های خالی', 'Days without daily PMS': 'روزهای بدون PMS روزانه',
    'zoomed - double-click shows all': 'بزرگ‌نمایی شده - دوبار کلیک همه را نشان می‌دهد',
    # ---- document tabs (docs_ui)
    'MOM & Letters': 'صورتجلسات و نامه‌ها', 'Contractors': 'پیمانکاران', 'Weekly & plans': 'هفتگی و برنامه‌ها', 'Action tracker': 'پیگیری اقدامات',
    'Daily files': 'فایل‌های روزانه', 'Their numbers': 'اعداد آنها', 'Document library': 'کتابخانه اسناد', 'Weekly reports & plans': 'گزارش‌های هفتگی و برنامه‌ها',
    'Open the file': 'باز کردن فایل', 'Show in folder': 'نمایش در پوشه', 'Export what is inside to Excel ...': 'خروجی محتوای فایل به اکسل ...',
    'Read': 'خواندن', 'Excel sheets': 'شیت‌های اکسل', 'Linked files': 'فایل‌های مرتبط',
    'Double-click opens the file. Same number = the Word and signed PDF of one MOM / letter; Same day = a contractor\'s Excel and its signed PDF.': 'دوبار کلیک فایل را باز می‌کند. شماره یکسان = ورد و PDF امضاشده یک صورتجلسه / نامه؛ روز یکسان = اکسل پیمانکار و PDF امضاشده آن.',
    'Dates ...': 'تاریخ‌ها ...', 'Party': 'طرف', 'Group': 'گروه', 'Topic': 'موضوع', 'Number': 'شماره', 'Words': 'کلمات',
    'also inside the files': 'داخل فایل‌ها هم', 'Clear': 'پاک کردن', 'Copy the files to a folder ...': 'کپی فایل‌ها به یک پوشه ...',
    'Export the list to Excel ...': 'خروجی فهرست به اکسل ...', 'All types': 'همه انواع', 'All': 'همه', 'any date': 'هر تاریخ', 'Title': 'عنوان',
    'Category': 'دسته', 'Folder': 'پوشه', 'Persian date': 'تاریخ شمسی', 'Pictures': 'تصاویر', 'Weekly reports': 'گزارش‌های هفتگی', 'Heavy lift': 'حمل سنگین',
    'Remain': 'باقیمانده', 'Remain analysis': 'تحلیل باقیمانده', '6 Month plan': 'برنامه ۶ ماهه', 'Holds': 'توقف‌ها',
    'Nothing loaded yet: Import files tab > Add folder (the folder of the documents), then Import.': 'هنوز چیزی بارگذاری نشده: زبانه ورود فایل‌ها > افزودن پوشه (پوشه اسناد)، سپس ورود.',
    'Invoices (WPA)': 'صورت‌وضعیت‌ها (WPA)', '2-WPA: what CSM claimed, what the employer approved, and our daily PMS on the period end': '2-WPA: ادعای CSM، تأیید کارفرما و PMS روزانه ما در پایان دوره',
    'Invoices (the final file of each)': 'صورت‌وضعیت‌ها (فایل نهایی هر کدام)', 'Files of this invoice (Excel, PDF sent, approval letter)': 'فایل‌های این صورت‌وضعیت (اکسل، PDF ارسالی، نامه تأیید)',
    'How an invoice is built ...': 'صورت‌وضعیت چگونه ساخته می‌شود ...', 'Draft the next invoice ...': 'پیش‌نویس صورت‌وضعیت بعدی ...', 'Find': 'یافتن',
    'only where claimed ≠ approved': 'فقط جایی که ادعا ≠ تأیید', 'only unit level and above': 'فقط سطح واحد و بالاتر',
    'Last approved': 'آخرین تأییدشده', 'This claimed': 'ادعای این دوره', 'Cum claimed': 'ادعای تجمعی', 'Our PMS actual': 'واقعی PMS ما', 'Approved - PMS': 'تأییدشده - PMS',
    'Lines': 'ردیف‌ها', 'Final': 'نهایی', 'Period end': 'پایان دوره', 'WPA': 'WPA',
    "Contractors' daily files": 'فایل‌های روزانه پیمانکاران', 'Latest with files': 'آخرین روز دارای فایل', 'Missing reports ...': 'گزارش‌های نرسیده ...',
    'Compare with our daily PMS ...': 'مقایسه با PMS روزانه ما ...', 'Daily reports': 'گزارش‌های روزانه', 'All their files': 'همه فایل‌های آنها',
    'Excel + PDF': 'اکسل + PDF', 'Excel only': 'فقط اکسل', 'PDF only': 'فقط PDF', 'nothing': 'هیچ', 'click a square to open that day': 'برای باز کردن هر روز روی مربع کلیک کنید',
    'Open Excel + PDF of the day': 'باز کردن اکسل + PDF آن روز', "Copy the day's files to a folder ...": 'کپی فایل‌های روز به یک پوشه ...',
    'Search all their files ...': 'جستجو در همه فایل‌های آنها ...', 'Nothing on this day': 'این روز چیزی نیست',
    'Update the document library': 'به‌روزرسانی کتابخانه اسناد', 'new and changed files only; the first run reads everything (hours)': 'فقط فایل‌های جدید و تغییرکرده؛ اجرای اول همه را می‌خواند (چند ساعت)',
    'read what is inside (Excel / Word)': 'خواندن محتوا (اکسل / ورد)', 'Start': 'شروع', 'Stop': 'توقف',
    'MOM action tracker': 'پیگیری اقدامات صورتجلسات', 'the action table of every MOM (Date | Responsible | Description): open, overdue, done': 'جدول اقدامات هر صورتجلسه (تاریخ | مسئول | شرح): باز، گذشته از موعد، انجام‌شده',
    'Meeting dates ...': 'تاریخ‌های جلسه ...', 'Mark done': 'انجام شد', 'Open again': 'باز کردن دوباره', 'Note ...': 'یادداشت ...', 'Open the MOM': 'باز کردن صورتجلسه',
    'Overdue': 'گذشته از موعد', 'Done': 'انجام‌شده', 'Status': 'وضعیت', 'Action': 'اقدام', 'Persian due': 'موعد شمسی', 'MOM actions': 'اقدامات صورتجلسات',
    "Contractors' missing daily reports": 'گزارش‌های روزانه نرسیده پیمانکاران', 'between their first and last report; Fridays skipped': 'بین اولین و آخرین گزارش؛ جمعه‌ها حساب نمی‌شوند',
    'last': 'آخرین', 'days': 'روز', 'skip Fridays': 'جمعه‌ها حساب نشوند', 'Problem': 'مشکل', 'All problems': 'همه مشکلات', 'No report': 'بدون گزارش',
    'Their daily Excel vs our daily PMS': 'اکسل روزانه آنها در برابر PMS روزانه ما', 'by Activity ID: today, cumulative and progress %': 'بر اساس شناسه فعالیت: امروز، تجمعی و درصد پیشرفت',
    'only differences': 'فقط تفاوت‌ها', 'Result': 'نتیجه', 'Their cumulative': 'تجمعی آنها', 'Our cumulative': 'تجمعی ما', 'Their sheet': 'شیت آنها', 'Our sheet': 'شیت ما',
    'Next invoice (WPA) draft': 'پیش‌نویس صورت‌وضعیت بعدی (WPA)', 'the last final invoice + our daily PMS on the period end; values only - check and copy into the invoice': 'آخرین صورت‌وضعیت نهایی + PMS روزانه ما در پایان دوره؛ فقط مقادیر - بررسی و در صورت‌وضعیت کپی کنید',
    'Export the draft to Excel ...': 'خروجی پیش‌نویس به اکسل ...', 'Source': 'منبع',
    "Contractors' numbers": 'اعداد پیمانکاران', 'Last 30 days': '۳۰ روز اخیر', 'Last 90 days': '۹۰ روز اخیر', 'Everything': 'همه',
    'Export days to Excel ...': 'خروجی روزها به اکسل ...', 'Latest report': 'آخرین گزارش', 'Manpower that day': 'نیروی انسانی آن روز',
    'Average manpower': 'میانگین نیروی انسانی', 'Machinery that day': 'ماشین‌آلات آن روز', 'Their overall actual': 'واقعی کل آنها', 'Days without a report': 'روزهای بدون گزارش',
    'Activities that moved': 'فعالیت‌های پیشرفت‌دار', 'Site activities & concerns': 'فعالیت‌ها و مشکلات کارگاه', 'Trade': 'تخصص',
    'Local day': 'بومی روز', 'Local night': 'بومی شب', 'Non-local day': 'غیربومی روز', 'Non-local night': 'غیربومی شب', 'Rest': 'استراحت', 'Total': 'جمع',
    'Machine': 'ماشین', 'Night': 'شب', 'Idle': 'بیکار', 'Repair': 'تعمیر', 'UOM': 'واحد اندازه', 'Up to now': 'تا امروز', 'Actual %': 'درصد واقعی', 'Plan %': 'درصد برنامه',
    'Today ': 'امروز', 'no reports in this period': 'در این دوره گزارشی نیست', 'machines / machine-hours as reported': 'ماشین / ساعت-ماشین طبق گزارش',
    'their top PMS row': 'ردیف بالای PMS آنها',
    # ---- texts added to the document tabs by other sessions (2026-11-25)
    'Open all': 'باز کردن همه', 'Copy this file + all of them to a folder ...': 'کپی این فایل و همه مرتبط‌ها به یک پوشه ...',
    'Actions open/all': 'اقدامات باز/همه', 'Att.': 'پیوست', 'Export everything ...': 'خروجی همه چیز ...', 'Export table ...': 'خروجی جدول ...',
    'Filter the table': 'فیلتر جدول', 'Found in': 'پیدا شده در', 'In progress': 'در جریان', 'Edit ...': 'ویرایش ...', 'Files': 'فایل‌ها',
    'How': 'چگونه', 'Persian': 'شمسی', 'Blank formats': 'فرم‌های خام', 'Letters': 'نامه‌ها', 'MOM': 'صورتجلسه', 'Pick dates': 'انتخاب تاریخ',
    'also inside the files (text, scans, actions)': 'داخل فایل‌ها هم (متن، اسکن، اقدامات)', 'Last 12 months': '۱۲ ماه اخیر',
    'Category ': 'دسته', 'Subject': 'موضوع', 'From': 'از', 'To': 'به', 'Ref.': 'عطف', 'Register': 'دفتر ثبت', 'Table': 'جدول',
    'Export': 'خروجی', 'Close': 'بستن', 'Cancel': 'انصراف', 'Refresh': 'تازه‌سازی', 'Save': 'ذخیره', 'Next': 'بعدی', 'Previous': 'قبلی',
    'Done ': 'انجام شد', 'Open': 'باز کردن', 'Due date': 'موعد', 'Days late': 'روز تأخیر', 'Responsible ': 'مسئول',
    'gap': 'اختلاف', 'week before': 'هفته قبل', 'past due': 'گذشته از موعد', 'plan': 'برنامه', 'actual': 'واقعی',
    'MOM & Letters register': 'دفتر صورتجلسات و نامه‌ها', 'Next due': 'موعد بعدی', 'No action': 'بدون اقدام', 'Open the files': 'باز کردن فایل‌ها',
    'Owner': 'مسئول', 'Reply due': 'موعد پاسخ', 'inside the files too (Word, scans, actions)': 'داخل فایل‌ها هم (ورد، اسکن، اقدامات)',
    'no status yet': 'هنوز وضعیتی ندارد', 'open actions': 'اقدامات باز', 'with attachments': 'با پیوست', 'Closed': 'بسته شده',
    'Install Persian OCR': 'نصب OCR فارسی', 'Where': 'کجا', 'Weekly Excel and PowerPoint exporter': 'خروجی هفتگی اکسل و پاورپوینت',
    'English': 'انگلیسی',
}
FA_LOWER = {}
_STYLES = ('.', 'TButton', 'TLabel', 'TCheckbutton', 'TRadiobutton', 'TNotebook.Tab', 'Side.TNotebook.Tab', 'Treeview', 'Treeview.Heading',
           'TLabelframe.Label', 'Card.TLabelframe.Label', 'Big.TButton', 'Red.TLabel', 'TEntry', 'TCombobox', 'TMenubutton')
_PREFIX = re.compile(r'^([^\w\(\[«"\']+)\s*(.+?)$', re.S)


def merge(fa):
    """FA of importer_app gets the texts of the later parts (its own entries win)"""
    for k, v in FA_UI.items():
        fa.setdefault(k, v)
    FA_LOWER.clear()
    FA_LOWER.update({k.strip().lower(): v for k, v in fa.items()})
    _M[0] = fa
    return fa


_M = [FA_UI]


def fa_text(text):
    """Persian for a text, or None"""
    t = str(text)
    core = t.strip()
    if not core or re.search(r'[؀-ۿ]', core):
        return None
    M = _M[0]
    if not FA_LOWER:
        merge(dict(M))
    for c in (core, core.rstrip(':')):
        if c in M:
            return t.replace(c, M[c])
        if c.lower() in FA_LOWER:
            return t.replace(c, FA_LOWER[c.lower()])
    m = _PREFIX.match(core)
    if m and m.group(2):
        rest = m.group(2).strip()
        v = M.get(rest) or FA_LOWER.get(rest.lower())
        if v:
            return t.replace(rest, v)
    return None


def _fa_font():
    try:
        import docs_ui
        return docs_ui.FA_FONT
    except Exception:
        return None


def _set_font(w, fam):
    if not fam:
        return
    try:
        import tkinter.font as tkf
        f = tkf.Font(root=w, font=w.cget('font')).actual()
        if f.get('family') != fam:
            w.configure(font=(fam, f.get('size', 9), f.get('weight', 'normal')))
    except Exception:
        pass


def fa_styles(app):
    """ttk widgets take their font from the style: use Vazirmatn (same size / weight) for the whole Persian interface"""
    fam = _fa_font()
    if not fam:
        return
    s = ttk.Style(app)
    import tkinter.font as tkf
    for name in _STYLES:
        try:
            cur = s.lookup(name, 'font') or 'TkDefaultFont'
            f = tkf.Font(root=app, font=cur).actual()
            s.configure(name, font=(fam, f.get('size', 9), f.get('weight', 'normal')))
        except Exception:
            pass
    for opt in ('*Menu.font', '*Label.font', '*Button.font', '*Radiobutton.font', '*Checkbutton.font', '*Listbox.font'):
        try:
            app.option_add(opt, (fam, 9))
        except Exception:
            pass


def translate(w):
    """Persian texts on w and everything inside it (labels, buttons, tabs, table headings, window titles, label variables)"""
    fam = _fa_font()

    def one(ch):
        try:
            keys = tk.Misc.keys(ch)          # not ch.keys(): some windows have their own .keys dict
        except Exception:
            keys = ()
        try:
            if 'text' in keys:
                n = fa_text(ch.cget('text'))
                if n:
                    ch.configure(text=n)
                    if 'font' in keys and not isinstance(ch, ttk.Widget):
                        _set_font(ch, fam)
            if 'textvariable' in keys and ch.winfo_class() in ('Label', 'TLabel'):
                var = str(ch.cget('textvariable'))
                if var:
                    n = fa_text(ch.getvar(var))
                    if n:
                        ch.setvar(var, n)
                    if not isinstance(ch, ttk.Widget):
                        _set_font(ch, fam)
            if isinstance(ch, ttk.Treeview):
                for col in ch['columns']:
                    n = fa_text(ch.heading(col, 'text'))
                    if n:
                        ch.heading(col, text=n)
            elif isinstance(ch, ttk.Notebook):
                for tab in ch.tabs():
                    n = fa_text(ch.tab(tab, 'text'))
                    if n:
                        ch.tab(tab, text=n)
            elif isinstance(ch, (tk.Toplevel, tk.Tk)):
                n = fa_text(ch.title())
                if n:
                    ch.title(n.strip())
            elif isinstance(ch, tk.Menu):
                menu(ch)
        except tk.TclError:
            pass
        for c in ch.winfo_children():
            one(c)
    one(w)


def menu(m):
    try:
        last = m.index('end')
    except tk.TclError:
        return
    if last is None:
        return
    fam = _fa_font()
    for i in range(last + 1):
        try:
            if m.type(i) in ('command', 'cascade', 'radiobutton', 'checkbutton'):
                n = fa_text(m.entrycget(i, 'label'))
                if n:
                    m.entryconfigure(i, label=n)
                if fam:
                    m.entryconfigure(i, font=(fam, 9))
                if m.type(i) == 'cascade':
                    menu(m.nametowidget(m.entrycget(i, 'menu')))
        except tk.TclError:
            pass


# ------------------------------------------------------------------ dark
BG, BG2, FG, MUT, ACC, LINE = '#0f1c30', '#15253f', '#e6e6e6', '#9aa4ad', '#4aa3ff', '#28426a'
LIGHT_BG = {'white': BG, '#ffffff': BG, '#fff': BG, 'systembuttonface': BG, '#f0f0f0': BG, '#d9d9d9': BG, 'systemwindow': BG2,
            '#fbfcfd': BG2, '#f6f8fa': BG2, '#f4f7f9': BG2, '#e9f1f5': BG2, '#eef3f6': BG2, '#f2f6f8': BG2,
            '#dfe5ea': LINE, '#e3e8ec': LINE, '#d5dbe0': LINE}
DARK_FG = {'#333': FG, '#333333': FG, 'black': FG, '#000000': FG, 'systembuttontext': FG, 'systemwindowtext': FG, '#222': FG, '#222222': FG,
           '#555': MUT, '#555555': MUT, '#666': MUT, '#666666': MUT, '#777': MUT, '#777777': MUT, '#6b7680': MUT, '#1f6f8b': ACC}


def retheme(w):
    """dark colours for w and everything inside it (only colours that are still the light defaults are changed)"""
    def one(ch):
        cls = ch.winfo_class()
        try:
            if cls in ('Frame', 'Label', 'Canvas', 'Toplevel', 'Labelframe', 'Radiobutton', 'Checkbutton', 'Button', 'Message', 'Scale', 'Tk'):
                b = str(ch.cget('bg')).lower()
                if b in LIGHT_BG:
                    ch.configure(bg=LIGHT_BG[b])
                if cls not in ('Frame', 'Canvas', 'Toplevel', 'Tk'):
                    f = str(ch.cget('fg')).lower()
                    if f in DARK_FG:
                        ch.configure(fg=DARK_FG[f])
                if cls in ('Radiobutton', 'Checkbutton', 'Button'):
                    if str(ch.cget('activebackground')).lower() in LIGHT_BG:
                        ch.configure(activebackground='#1f3a60', activeforeground=FG)
                    if cls != 'Button' and str(ch.cget('selectcolor')).lower() in LIGHT_BG:
                        ch.configure(selectcolor=BG2)
            elif cls in ('Text', 'Listbox', 'Entry', 'Spinbox'):
                if str(ch.cget('bg')).lower() in LIGHT_BG:
                    ch.configure(bg=BG2, fg=FG)
                    if cls != 'Listbox':
                        ch.configure(insertbackground=FG)
            elif cls == 'Treeview':
                ch.tag_configure('odd', background='#262c32')
        except tk.TclError:
            pass
        for c in ch.winfo_children():
            one(c)
    one(w)


# ------------------------------------------------------------------ hooks
def _app(w):
    try:
        return w._root()
    except Exception:
        return None


def retouch(w):
    try:
        if not w.winfo_exists():
            return
        app = _app(w)
        st = getattr(app, 'settings', {}) or {}
        if st.get('theme') == 'dark':
            retheme(w)
        if st.get('lang') == 'fa':
            translate(w)
    except Exception as e:
        print('ui_look:', e)


def later(w, ms=(0, 1200, 4000, 9000)):
    """retouch now-ish and again when the data of the page has come in"""
    for t in ms:
        try:
            (w.after_idle if t == 0 else (lambda fn, t=t: w.after(t, fn)))(lambda: retouch(w))
        except Exception:
            pass


def install(app):
    if getattr(app, '_ui_look', False):
        return
    app._ui_look = True
    st = getattr(app, 'settings', {}) or {}
    if st.get('theme') != 'dark' and st.get('lang') != 'fa':
        return            # nothing to do in English + light (the look changes with a restart)

    def tab(e):
        nb = e.widget
        try:
            sel = nb.select()
            if sel:
                later(nb.nametowidget(sel))
        except Exception:
            pass

    def mapped(e):
        if isinstance(e.widget, tk.Toplevel) and not e.widget.overrideredirect():
            later(e.widget)
    app.bind_class('TNotebook', '<<NotebookTabChanged>>', tab, add='+')
    app.bind_class('Toplevel', '<Map>', mapped, add='+')

    def sweep():
        """<Map> does not always arrive (seen in long runs): every second, new windows of the app get retouched too"""
        try:
            for w in app.winfo_children():
                if isinstance(w, tk.Toplevel) and not getattr(w, '_ui_seen', False) and not w.overrideredirect():
                    w._ui_seen = True
                    later(w)
        except Exception:
            pass
        app.after(1000, sweep)
    app.after(1500, sweep)
    if st.get('lang') == 'fa':
        fa_styles(app)
    later(app, (0, 2000))


def chart_pal(w):
    """chart colours of the app (light / dark) for any widget"""
    app = _app(w)
    try:
        return app.pal()
    except Exception:
        dark = (getattr(app, 'settings', {}) or {}).get('theme') == 'dark'
        return ({'bg': BG, 'fg': FG, 'grid': LINE, 'axis': MUT, 'plan': ACC, 'act': '#ff8a5c', 'today': '#c9a227'} if dark else
                {'bg': 'white', 'fg': '#333', 'grid': '#e3e8ec', 'axis': '#777', 'plan': '#1f6f8b', 'act': '#e8542b', 'today': '#b58900'})

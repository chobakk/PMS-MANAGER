"""Excel serial dates, Jalali (Persian) calendar, and the dim.Date rows."""
import datetime as dt

EPOCH = dt.date(1899, 12, 30)
PROJECT_START = dt.date(2025, 4, 22)
J_MONTHS = ['فروردین', 'اردیبهشت', 'خرداد', 'تیر', 'مرداد', 'شهریور', 'مهر', 'آبان', 'آذر', 'دی', 'بهمن', 'اسفند']
J_MONTHS_EN = ['Farvardin', 'Ordibehesht', 'Khordad', 'Tir', 'Mordad', 'Shahrivar', 'Mehr', 'Aban', 'Azar', 'Dey', 'Bahman', 'Esfand']


def from_serial(v):
    try:
        n = float(v)
    except (TypeError, ValueError):
        return None
    if n < 20000 or n > 80000:          # not a plausible date (1954..2119)
        return None
    return EPOCH + dt.timedelta(days=int(n))


def gregorian_to_jalali(d):
    gy, gm, gd = d.year, d.month, d.day
    g_d_m = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334]
    gy2 = gy + 1 if gm > 2 else gy
    days = 355666 + (365 * gy) + ((gy2 + 3) // 4) - ((gy2 + 99) // 100) + ((gy2 + 399) // 400) + gd + g_d_m[gm - 1]
    jy = -1595 + (33 * (days // 12053))
    days %= 12053
    jy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        jy += (days - 1) // 365
        days = (days - 1) % 365
    if days < 186:
        jm, jd = 1 + days // 31, 1 + days % 31
    else:
        jm, jd = 7 + (days - 186) // 30, 1 + (days - 186) % 30
    return jy, jm, jd


def jalali_to_gregorian(jy, jm, jd):
    jy += 1595
    days = -355668 + (365 * jy) + ((jy // 33) * 8) + (((jy % 33) + 3) // 4) + jd
    days += (jm - 1) * 31 if jm < 7 else ((jm - 7) * 30) + 186
    gy = 400 * (days // 146097)
    days %= 146097
    if days > 36524:
        days -= 1
        gy += 100 * (days // 36524)
        days %= 36524
        if days >= 365:
            days += 1
    gy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        gy += (days - 1) // 365
        days = (days - 1) % 365
    gd = days + 1
    leap = (gy % 4 == 0 and gy % 100 != 0) or (gy % 400 == 0)
    sal_a = [0, 31, 29 if leap else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    gm = 0
    while gm < 13 and gd > sal_a[gm]:
        gd -= sal_a[gm]
        gm += 1
    return dt.date(gy, gm, gd)


def date_key(d):
    return d.year * 10000 + d.month * 100 + d.day


def date_rows(start=dt.date(2024, 1, 1), end=dt.date(2031, 12, 31)):
    d = start
    while d <= end:
        jy, jm, jd = gregorian_to_jalali(d)
        dow = (d.weekday() + 2) % 7 + 1          # Sat=1 .. Fri=7
        week_end = d + dt.timedelta(days=(4 - d.weekday()) % 7)   # next Friday (or today)
        if d.day >= 26:
            pe = (d.replace(day=1) + dt.timedelta(days=32)).replace(day=25)
        else:
            pe = d.replace(day=25)
        pday = (d - PROJECT_START).days + 1
        pweek = ((week_end - (PROJECT_START + dt.timedelta(days=(4 - PROJECT_START.weekday()) % 7))).days // 7) + 1
        yield {
            'DateKey': date_key(d), 'Date': d, 'Year': d.year, 'Quarter': (d.month - 1) // 3 + 1, 'Month': d.month,
            'MonthName': d.strftime('%b'), 'YearMonth': d.strftime('%Y-%m'), 'Day': d.day, 'DayOfWeek': dow,
            'DayName': d.strftime('%A'), 'IsFriday': 1 if d.weekday() == 4 else 0, 'WeekEnd': week_end,
            'ProjectWeekNo': pweek if pday >= 1 else None, 'ProjectDayNo': pday if pday >= 1 else None,
            'PeriodEnd': pe, 'PeriodName': pe.strftime('%Y-%m'),
            'JYear': jy, 'JMonth': jm, 'JDay': jd, 'JDate': f'{jy:04d}/{jm:02d}/{jd:02d}', 'JYearMonth': f'{jy:04d}/{jm:02d}',
            'JMonthName': J_MONTHS[jm - 1], 'JMonthNameEn': J_MONTHS_EN[jm - 1],
        }
        d += dt.timedelta(days=1)

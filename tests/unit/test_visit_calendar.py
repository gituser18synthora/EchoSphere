"""Synthetic visit expressions and resolved readbacks for local calendars."""
from datetime import date, datetime

import pytest

from shared.orchestration import lang, visit_datetime as vd

TODAY = date(2026, 12, 21)
ROWS = [
    ("te", "పద్నాలుగు", "ఏప్రిల్", "సాయంత్రం", "నాలుగు", "గంటలకు", "౪", "కాదు",
     "శనివారం, డిసెంబర్ 26న", "సాయంత్రం నాలుగున్నరకు"),
    ("kn", "ಹದಿನಾಲ್ಕು", "ಏಪ್ರಿಲ್", "ಸಂಜೆ", "ನಾಲ್ಕು", "ಗಂಟೆಗೆ", "೪", "ಬೇಡ",
     "ಶನಿವಾರ, ಡಿಸೆಂಬರ್ 26ರಂದು", "ಸಂಜೆ ನಾಲ್ಕೂವರೆಗೆ"),
    ("ml", "പതിനാല്", "ഏപ്രിൽ", "വൈകുന്നേരം", "നാല്", "മണിക്ക്", "൪", "അല്ല",
     "ശനിയാഴ്ച, ഡിസംബർ 26-ന്", "വൈകുന്നേരം നാലര മണിക്ക്"),
    ("ta", "பதினான்கு", "ஏப்ரல்", "சாயங்காலம்", "நான்கு", "மணிக்கு", "௪", "இல்லை",
     "சனிக்கிழமை, டிசம்பர் 26 அன்னைக்கு", "சாயங்காலம் நாலரை மணிக்கு"),
    ("gu", "ચૌદ", "એપ્રિલ", "સાંજે", "ચાર", "વાગ્યે", "૪", "નહીં",
     "શનિવાર, 26 ડિસેમ્બરે", "સાંજે સાડા 4 વાગ્યે"),
]


@pytest.mark.parametrize("code,number,month,period,hour,unit,digit,no,day,half", ROWS)
def test_pack_visits(code, number, month, period, hour, unit, digit, no, day, half):
    pack = lang.get(code)
    tomorrow, following = pack.calendar.relative[1:]
    assert vd.extract_day(f"{tomorrow} {no}, {following}") == following
    assert vd.extract_day(f"{tomorrow} 2033") is None
    assert vd.extract_day(f"{month} {unit} {number}") is None
    for text in (f"{number} {month} 2033", f"{month} {number} 2033"):
        assert vd.parse_day(vd.extract_day(text), TODAY).value == date(2033, 4, 14)
    for h in (digit, hour, "4"):
        clock = f"{h} {unit}"
        when = f"{period} {clock}"
        text = f"{digit}{month} {when}"
        assert vd.extract_day(text) == digit + month
        assert vd.extract_time(text) == when
        assert vd.normalize_time(vd.parse_time(when)) == "16:00"
        assert vd.parse_time(clock).kind == "ambiguous"
        assert vd.normalize_time(vd.parse_time(vd.compose_time(period, clock))) == "16:00"
    assert vd.spoken_day(date(2026, 12, 26), TODAY, code + "-IN") == day
    assert vd.spoken_time("16:00", code) == f"{period} 4 {unit}"
    assert vd.spoken_time("16:30", code) == half
    assert vd.normalize_time(vd.parse_time(vd.extract_time(half))) == "16:30"
    for key in ("morning", "afternoon", "evening", "night"):
        label = vd.spoken_time(key, code)
        assert vd.normalize_time(vd.parse_time(vd.extract_time(label))) == key
    for reason in vd._DEFAULT_REPLIES:
        reply = vd.rejection_reply({}, reason, code)
        assert reply and reply != vd.rejection_reply({}, reason, "hi")
    config = dict(type="future_datetime", dayVariables=["day"], timeVariables=["clock"], normalizedDayVariable="iso",
                  normalizedTimeVariable="time")
    slots = {"day": tomorrow, "clock": f"{digit} {unit}"}
    now = datetime(2026, 12, 21, 10)
    verdict = vd.validate_ask(config, slots, now)
    assert verdict.reason == "time_ambiguous"
    for name in verdict.clear:
        slots.pop(name, None)
    slots["clock"] = period
    assert vd.validate_ask(config, slots, now).ok
    assert (slots["iso"], slots["time"]) == ("2026-12-22", "16:00")


@pytest.mark.parametrize("text,month", [
    ("14 డిసెంబర్‌లో 2033", 12), ("14 ಡಿಸೆಂಬರಿಗೆ 2033", 12),
    ("14 ഏപ്രിലിൽ 2033", 4), ("14 ஜனவரியில் 2033", 1), ("14 જાન્યુઆરીએ 2033", 1),
    ("ఆగస్టు నెల 14వ తేదీ 2033", 8), ("ಜೂನ್ ತಿಂಗಳ 14ನೇ ದಿನಾಂಕ 2033", 6),
    ("ഡിസംബർ മാസം 14-ാം തീയതി 2033", 12), ("மார்ச் மாதம் 14ஆம் தேதி 2033", 3),
    ("એપ્રિલ મહિને 14મી તારીખ 2033", 4),
])
def test_complete_month_year(text, month):
    assert vd.parse_day(vd.extract_day(text), TODAY).value == date(2033, month, 14)


@pytest.mark.parametrize("text,expected", [
    ("એપ્રિલ 4 સાંજે 5 વાગ્યે", "17:00"),
    ("એપ્રિલ 4 સાંજે 5", "17:00"),
    ("એપ્રિલ 4 સાંજે", "evening"),
])
def test_month_first_then_period(text, expected):
    assert vd.extract_day(text) == "એપ્રિલ 4"
    assert vd.normalize_time(vd.parse_time(vd.extract_time(text))) == expected


@pytest.mark.parametrize("text,expected", [
    ("સાંજે સવા ચાર વાગ્યે", "16:15"), ("સાંજે પોણા પાંચ વાગ્યે", "16:45"),
    ("સાંજે સાડા ચાર વાગ્યે", "16:30"), ("సాయంత్రం నాలుగున్నర గంటలకు", "16:30"),
    ("ಸಂಜೆ ನಾಲ್ಕೂವರೆ ಗಂಟೆಗೆ", "16:30"), ("மாலை நாலு மணிக்கு", "16:00"),
    ("വൈകിട്ട് നാലു മണിക്ക്", "16:00"),
])
def test_spoken_variants(text, expected):
    assert vd.normalize_time(vd.parse_time(vd.extract_time(text))) == expected


def test_numeric_month_is_not_a_trailing_hour():
    assert vd.extract_day("14-04 સાંજે") == "14-04"
    assert vd.extract_time("14-04 સાંજે") == "સાંજે"


@pytest.mark.parametrize("text", ["14 તારીખ April", "કાલે April", "14 તારીખ 2033", "14 તારીખ 4:3"])
def test_unattached_calendar_detail_requires_clarification(text):
    assert vd.extract_day(text) is None
    assert vd.parse_day(text, TODAY).kind == "unknown"


@pytest.mark.parametrize("code", ["te", "kn", "ml", "ta", "gu"])
def test_pack_day_repetition_and_conflicting_constraints(code):
    from datetime import timedelta

    pack = lang.get(code)
    for offset in (0, 1, 2, 8, 29, 100, 370, 730):
        day = TODAY + timedelta(days=offset)
        readback = vd.spoken_day(day, TODAY, code)
        assert vd.parse_day(vd.extract_day(readback, TODAY), TODAY).value == day
        wrong = vd._WEEKDAYS_EN[(day.weekday() + 1) % 7]
        assert vd.extract_day(f"{readback}, {wrong}", TODAY) is None
    month = pack.month_words[4][0]
    ordinal = pack.ordinal_suffixes[0]
    for mixed in (f"9{ordinal} April", f"April 9{ordinal}"):
        assert vd.parse_day(vd.extract_day(mixed, TODAY), TODAY).value == date(2027, 4, 9)
    assert vd.extract_day(f"{month}xyz 9 {pack.date_words[0]}", TODAY) is None
    assert vd.extract_day(f"{pack.calendar.relative[1]}, 23/12/2026", TODAY) is None


@pytest.mark.parametrize("code", ["te", "kn", "ml", "ta", "gu"])
def test_pack_clock_preserves_all_minutes_and_markers(code):
    cal = lang.get(code).calendar
    evening = cal.periods[2].split()[0]
    unit = cal.units.split()[0]
    minutes = cal.minutes.split()[0]
    for tail in ("5:", "5:03:12", "5 PM AM", "5 AM", "05:30 AM", "18 AM",
                 f"5 {unit} thirty", "5 minutes", f"5 {unit} 10 {unit}", f"5:30 {unit} 10 {minutes}", f"5 {unit} 40"):
        captured = vd.extract_time(f"{evening} {tail}")
        assert captured and vd.parse_time(captured).kind in ("unknown", "invalid")
    assert vd.normalize_time(vd.parse_time(vd.extract_time(f"{evening} six thirty"))) == "18:30"
    mixed = f"{cal.relative[1]} 18:00 morning"
    assert vd.parse_time(vd.extract_time(mixed)).kind == "unknown"
    for period in ("evening", "PM", evening):
        composed = vd.compose_time(period, f"6:35 {unit}")
        assert vd.normalize_time(vd.parse_time(composed)) == "18:35"


@pytest.mark.parametrize("code,expected", [("te", 24), ("kn", 25), ("ml", 27), ("ta", 31), ("gu", 27)])
def test_more_spoken_days(code, expected):
    pack = lang.get(code)
    month = pack.month_words[3][0]
    words = pack.calendar.numbers.split()
    stems = pack.calendar.tens[expected // 10 - 2].split()
    numbers = [words[expected - 1]] + [f"{stem} {words[expected % 10 - 1]}" for stem in stems]
    for number in numbers:
        for text in (f"{month} {number}", f"{number} {month}"):
            assert vd.parse_day(vd.extract_day(text, TODAY), TODAY).value == date(2027, 3, expected)

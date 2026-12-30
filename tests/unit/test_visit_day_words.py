"""Days and times a Hindi/English caller says in words the reader lacked.

Local call cv_df7f1d6f4773 (2026-12-31, bot_44a50e8c4146): the caller said
"next Monday, 7 in the morning" three times. The recognizer wrote "नेक्स्ट
मंडे" and the reader knew "monday" and "सोमवार" but not "मंडे", so the bot
kept asking for the day until the caller said "परसों".
"""
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

import shared.orchestration.visit_datetime as vd
from shared.orchestration.lang import visit_words

TODAY = date(2026, 12, 31)                     # a Thursday
NOW = datetime(2026, 12, 31, 0, 8, tzinfo=ZoneInfo("Asia/Kolkata"))


def day(text):
    """(what the caller said, resolved date) as the workflow reads the turn."""
    span = vd.extract_day(text, TODAY)
    return span, (vd.parse_day(span, TODAY).value if span else None)


def resolved(text):
    span = vd.extract_day(text, TODAY)
    return vd.parse_day(span, TODAY) if span else None


class TestTheCall:
    @pytest.mark.parametrize("text", [
        "नेक्स्ट मंडे। सुबह 7 बजे।",
        "बताया ना, नेक्स्ट मंडे सुबह 7 बजे।",
        "नेक्स्ट मंडे।",
        "Next Monday.",                        # the same answer before it was read again in Hindi
    ])
    def test_next_monday_is_read(self, text):
        span, value = day(text)
        assert value == date(2027, 1, 4)
        assert span.lower() in ("नेक्स्ट मंडे", "next monday")

    def test_the_time_said_with_it_is_kept(self):
        assert vd.extract_time("नेक्स्ट मंडे। सुबह 7 बजे।") == "सुबह 7 बजे"

    def test_the_ask_accepts_it_and_writes_the_resolved_values(self):
        config = {"type": "future_datetime", "dayVariables": ["visit_day"], "timeVariables": ["visit_time"],
                  "normalizedDayVariable": "visit_date_iso", "normalizedTimeVariable": "visit_time_24h"}
        slots = {"visit_day": "नेक्स्ट मंडे", "visit_time": "सुबह 7 बजे"}
        assert vd.validate_ask(config, slots, NOW).ok
        assert slots["visit_date_iso"] == "2027-01-04"
        assert slots["visit_time_24h"] == "07:00"
        assert slots["visit_day"] == "नेक्स्ट मंडे"       # the caller's words are not rewritten


class TestEnglishWrittenInDevanagari:
    @pytest.mark.parametrize("text, expected", [
        ("मंडे", date(2027, 1, 4)), ("ट्यूसडे", date(2027, 1, 5)), ("ट्यूज़डे", date(2027, 1, 5)),
        ("वेडनेसडे", date(2027, 1, 6)), ("वेन्सडे", date(2027, 1, 6)), ("थर्सडे", date(2027, 1, 7)),
        ("फ्राइडे", date(2027, 1, 1)), ("फ्राईडे", date(2027, 1, 1)), ("सैटरडे", date(2027, 1, 2)),
        ("सैटर्डे", date(2027, 1, 2)), ("संडे", date(2027, 1, 3)), ("सन्डे", date(2027, 1, 3)),
        ("टुडे", date(2026, 12, 31)), ("टुमॉरो", date(2027, 1, 1)), ("टुमारो", date(2027, 1, 1)),
        ("डे आफ्टर टुमॉरो", date(2027, 1, 2)),
        ("दिस मंडे", date(2027, 1, 4)), ("कमिंग मंडे", date(2027, 1, 4)), ("अगले मंडे", date(2027, 1, 4)),
        ("इस संडे", date(2027, 1, 3)), ("मंडे को", date(2027, 1, 4)),
        ("फाइव जनवरी", date(2027, 1, 5)), ("फिफ्थ जनवरी", date(2027, 1, 5)),
        ("फर्स्ट जनवरी", date(2027, 1, 1)), ("5 जैनुअरी", date(2027, 1, 5)),
        ("ट्वेंटी फिफ्थ", date(2027, 1, 25)), ("ट्वेंटी फिफ्थ जनवरी", date(2027, 1, 25)),
        ("आफ्टर टू डेज", date(2027, 1, 2)),
    ])
    def test_day(self, text, expected):
        assert day(text)[1] == expected

    def test_what_is_returned_is_what_the_caller_said(self):
        assert vd.extract_day("जी, नेक्स्ट वीक फ्राइडे को आ जाइए", TODAY) == "नेक्स्ट वीक फ्राइडे"

    @pytest.mark.parametrize("text, minutes, period", [
        ("सेवन एएम", 7 * 60, None), ("7 एएम", 7 * 60, None), ("7 ए एम", 7 * 60, None),
        ("फोर पीएम", 16 * 60, None), ("4 पीएम", 16 * 60, None),
        ("मॉर्निंग 7 बजे", 7 * 60, "morning"), ("इवनिंग 5 बजे", 17 * 60, "evening"),
        ("ईवनिंग फाइव ओ क्लॉक", 17 * 60, "evening"), ("नाइट में 8 बजे", 20 * 60, "night"),
        ("ऐट फाइव पीएम", 17 * 60, None),
    ])
    def test_exact_time(self, text, minutes, period):
        parsed = vd.parse_time(vd.extract_time(text))
        assert (parsed.kind, parsed.candidates, parsed.period) == ("exact", (minutes,), period)

    @pytest.mark.parametrize("text, period", [
        ("मॉर्निंग में", "morning"), ("आफ्टरनून", "afternoon"), ("इवनिंग में", "evening"),
    ])
    def test_part_of_the_day(self, text, period):
        parsed = vd.parse_time(vd.extract_time(text))
        assert (parsed.kind, parsed.period) == ("period", period)

    def test_a_bare_hour_still_asks_morning_or_evening(self):
        assert vd.parse_time(vd.extract_time("टेन थर्टी")).kind == "ambiguous"

    def test_the_answer_to_morning_or_evening_completes_the_hour(self):
        assert vd.parse_time(vd.compose_time("पीएम", "4 बजे")).candidates == (16 * 60,)
        assert vd.parse_time(vd.compose_time("इवनिंग", "5 बजे")).candidates == (17 * 60,)

    @pytest.mark.parametrize("text", [
        "एक सेकंड",                 # a moment, not the second of the month
        "बस दो सेकंड रुकिए",
        "वन विभाग से बोल रहा हूँ",      # "वन" is a forest here
    ])
    def test_other_meanings_are_not_days_or_times(self, text):
        assert vd.extract_day(text, TODAY) is None
        assert vd.extract_time(text) is None

    def test_other_text_is_left_alone(self):
        text = "कल शाम 5 बजे आ जाइए"
        rewritten, said = visit_words.latin_view(text)
        assert rewritten == text and said(0, 2) == "कल"

    def test_spans_map_back_to_the_callers_words(self):
        rewritten, said = visit_words.latin_view("जी नेक्स्ट मंडे को")
        assert rewritten == "जी next monday को"
        start = rewritten.index("next")
        assert said(start, start + len("next monday")) == "नेक्स्ट मंडे"


class TestOtherHindiNames:
    @pytest.mark.parametrize("text, expected", [
        ("इतवार", date(2027, 1, 3)), ("itwar", date(2027, 1, 3)), ("वीरवार", date(2027, 1, 7)),
        ("veervar", date(2027, 1, 7)), ("शनिचर", date(2027, 1, 2)), ("shanichar", date(2027, 1, 2)),
        ("तरसों", date(2027, 1, 3)), ("नरसों", date(2027, 1, 3)),
        ("सोम को", date(2027, 1, 4)), ("मंगल को", date(2027, 1, 5)), ("बुध को", date(2027, 1, 6)),
        ("शुक्र को", date(2027, 1, 1)), ("शनि को", date(2027, 1, 2)),
        ("अगले रवि को", date(2027, 1, 3)), ("इस गुरु को", date(2027, 1, 7)),
        ("पहली तारीख", date(2027, 1, 1)), ("महीने की पहली", date(2027, 1, 1)),
        ("दूसरी तारीख को", date(2027, 1, 2)), ("सातवीं तारीख", date(2027, 1, 7)),
    ])
    def test_day(self, text, expected):
        assert day(text)[1] == expected

    @pytest.mark.parametrize("text", [
        "गुरु को",          # also a teacher
        "रवि को दे दूँगा",    # also a man's name
        "मंगल ही मंगल",
    ])
    def test_a_short_name_alone_is_not_a_day(self, text):
        assert vd.extract_day(text, TODAY) is None


class TestCountOfDays:
    @pytest.mark.parametrize("text, expected", [
        ("दो दिन बाद", date(2027, 1, 2)), ("2 din baad", date(2027, 1, 2)),
        ("तीन दिन के बाद", date(2027, 1, 3)), ("after 3 days", date(2027, 1, 3)),
        ("in 3 days", date(2027, 1, 3)), ("एक हफ्ते बाद", date(2027, 1, 7)),
        ("one week later", date(2027, 1, 7)), ("after a week", date(2027, 1, 7)),
        ("दो हफ्ते बाद", date(2027, 1, 14)),
    ])
    def test_today_plus_the_count(self, text, expected):
        assert day(text) == (text, expected)

    @pytest.mark.parametrize("text", ["दो तीन दिन बाद", "2-3 दिन बाद", "कुछ दिन बाद", "a few days later"])
    def test_a_range_is_asked_again(self, text):
        assert resolved(text).kind == "unknown"


class TestWeekdayOfANamedWeek:
    @pytest.mark.parametrize("text, expected", [
        ("अगले हफ्ते शुक्रवार", date(2027, 1, 8)),      # not tomorrow, which is this week's Friday
        ("next week Friday", date(2027, 1, 8)),
        ("Friday next week", date(2027, 1, 8)),
        ("नेक्स्ट वीक फ्राइडे", date(2027, 1, 8)),
        ("अगले हफ्ते आ जाइए, शुक्रवार को", date(2027, 1, 8)),
        ("अगले हफ्ते सोमवार", date(2027, 1, 4)),
        ("इस हफ्ते शुक्रवार", date(2027, 1, 1)),
        ("शुक्रवार", date(2027, 1, 1)),                 # no week named: the next one, as before
    ])
    def test_day(self, text, expected):
        assert day(text)[1] == expected

    def test_a_day_of_this_week_that_is_over_is_past(self):
        assert resolved("इस हफ्ते सोमवार").kind == "past"


class TestALimitIsNotTheDay:
    @pytest.mark.parametrize("text", [
        "सोमवार के बाद", "अगले सोमवार के बाद", "after Monday", "after next Monday", "before Monday",
        "5 तारीख के बाद", "5 तारीख से पहले", "before the 5th", "कल के बाद",
        "संडे को छोड़कर कोई भी दिन", "रविवार को छोड़कर", "except Sunday", "Sunday ke alawa",
    ])
    def test_it_is_kept_as_said_and_asked_again(self, text):
        span = vd.extract_day(text, TODAY)
        assert span and vd.parse_day(span, TODAY).kind == "unknown"
        assert vd.parse_day(text, TODAY).kind == "unknown"        # the whole turn, as a stored slot
        assert vd.validate_visit(span, "", NOW) == (False, "day_unclear")

    @pytest.mark.parametrize("text, expected", [
        ("सोमवार के बाद, मंगलवार को", date(2027, 1, 5)),              # the day named after the limit
        ("day after tomorrow", date(2027, 1, 2)),                    # "after" is part of the day
        ("सोमवार को आने से पहले call कर देना", date(2027, 1, 4)),     # the limit is on the call
        ("कल 5 बजे के बाद", date(2027, 1, 1)),                        # the limit is on the time
        ("सोमवार तक", date(2027, 1, 4)),                             # Monday is inside "by Monday"
    ])
    def test_a_day_that_stands_on_its_own_is_read(self, text, expected):
        assert day(text)[1] == expected


class TestNumberWordsWithAMonth:
    @pytest.mark.parametrize("text, expected", [
        ("पाँच जनवरी", date(2027, 1, 5)), ("पांच जनवरी", date(2027, 1, 5)),
        ("five January", date(2027, 1, 5)), ("January five", date(2027, 1, 5)),
        ("first January", date(2027, 1, 1)), ("twenty five January", date(2027, 1, 25)),
        ("चौबीस जनवरी", date(2027, 1, 24)), ("जनवरी की पाँच तारीख", date(2027, 1, 5)),
        ("मार्च की पाँच तारीख", date(2027, 3, 5)),        # was read as the coming 5th, in January
        ("मार्च की 5 तारीख", date(2027, 3, 5)),
        ("पाँच जनवरी 2027", date(2027, 1, 5)),
    ])
    def test_day(self, text, expected):
        span, value = day(text)
        assert (span, value) == (text, expected)

    def test_the_two_of_a_verb_is_not_a_date(self):
        assert vd.extract_day("visit कर दो जनवरी में", TODAY) is None

    def test_a_date_before_a_time_keeps_its_own_number(self):
        assert day("5 जनवरी दो बजे")[1] == date(2027, 1, 5)


class TestStillAsked:
    @pytest.mark.parametrize("text", ["सोमवार या मंगलवार", "कल या परसों", "Saturday Sunday", "कल नहीं"])
    def test_two_days_or_none(self, text):
        assert vd.extract_day(text, TODAY) is None

    @pytest.mark.parametrize("text", [
        "अगले हफ्ते", "next week", "नेक्स्ट वीक", "अगले महीने", "next month", "नेक्स्ट मंथ",
        "weekend", "वीकेंड पर", "महीने के आखिर में", "month end",
    ])
    def test_a_week_or_month_without_a_day(self, text):
        assert resolved(text).kind == "unknown"


class TestADayThatIsOver:
    """"पिछले सोमवार" was read as the coming Monday."""

    @pytest.mark.parametrize("text, expected", [
        ("पिछले सोमवार को", date(2026, 12, 28)), ("last Monday", date(2026, 12, 28)),
        ("लास्ट ट्यूसडे को हुआ था।", date(2026, 12, 29)),
        ("पिछले हफ्ते सोमवार को", date(2026, 12, 21)), ("last week Monday", date(2026, 12, 21)),
        ("पिछले वीक मंडे को हुआ था।", date(2026, 12, 21)),
    ])
    def test_it_is_past(self, text, expected):
        found = resolved(text)
        assert (found.kind, found.value) == ("past", expected)
        assert vd.validate_visit(vd.extract_day(text, TODAY), "", NOW) == (False, "day_past")

    @pytest.mark.parametrize("text, said", [
        ("पिछले सोमवार नहीं आए, इस शनिवार आइए", "इस शनिवार"),
        ("पिछले हफ्ते नहीं आए, शनिवार को आइए", "शनिवार"),       # a past week said apart
    ])
    def test_the_day_asked_for_wins_over_the_story(self, text, said):
        assert day(text) == (said, date(2027, 1, 2))
        assert vd.parse_day(text, TODAY).kind in ("ok", "past")


class TestNames:
    @pytest.mark.parametrize("text", ["Yes, this is Ravi.", "is guru ko bol do", "mangal pandey"])
    def test_a_name_is_not_a_weekday(self, text):
        assert vd.extract_day(text, TODAY) is None

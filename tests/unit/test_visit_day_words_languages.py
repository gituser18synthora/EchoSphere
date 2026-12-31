"""The visit day and time in Telugu, Kannada, Malayalam, Tamil and Gujarati.

The same gaps a Hindi call had (see test_visit_day_words.py) in the other
five languages of bot_44a50e8c4146: an English day or clock word written in
the script of the call ("నెక్స్ట్ మండే", "செவன் ஏஎம்") was not read, "two
days later" and "next month's 5th" were not read, and "next week Friday"
said on a Thursday was booked for the next day.

The phrases were written for these tests; no recorded call in these
languages reaches the visit question yet.
"""
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

import shared.orchestration.visit_datetime as vd
from shared.orchestration.lang import visit_words

TODAY = date(2026, 12, 31)                     # a Thursday
NOW = datetime(2026, 12, 31, 0, 8, tzinfo=ZoneInfo("Asia/Kolkata"))
LANGUAGES = ("te", "kn", "ml", "ta", "gu")


def cases(rows):
    """One case per language of every row: (id, phrase, expected)."""
    return [pytest.param(phrase, expected, id=f"{name}-{code}")
            for name, expected, phrases in rows for code, phrase in zip(LANGUAGES, phrases)]


def resolved(text):
    span = vd.extract_day(text, TODAY)
    return vd.parse_day(span, TODAY) if span else None


def clock(text):
    span = vd.extract_time(text)
    return vd.parse_time(span) if span else None


DAYS = [
    ("monday-in-script", date(2027, 1, 4), ["మండే", "ಮಂಡೆ", "മൺഡേ", "மண்டே", "મંડે"]),
    ("friday-in-script", date(2027, 1, 1), ["ఫ్రైడే", "ಫ್ರೈಡೆ", "ഫ്രൈഡേ", "ஃப்ரைடே", "ફ્રાઇડે"]),
    ("next-monday-in-script", date(2027, 1, 4),
     ["నెక్స్ట్ మండే", "ನೆಕ್ಸ್ಟ್ ಮಂಡೆ", "നെക്സ്റ്റ് മൺഡേ", "நெக்ஸ்ட் மண்டே", "નેક્સ્ટ મંડે"]),
    ("monday-with-an-ending", date(2027, 1, 4),
     ["మండేకి రండి", "ಮಂಡೆಗೆ ಬನ್ನಿ", "മൺഡേക്ക് വരൂ", "மண்டேக்கு வாங்க", "મંડેએ આવો"]),
    ("next-week-friday", date(2027, 1, 8),
     ["వచ్చే వారం శుక్రవారం", "ಮುಂದಿನ ವಾರ ಶುಕ್ರವಾರ", "അടുത്ത ആഴ്ച വെള്ളിയാഴ്ച", "அடுத்த வாரம் வெள்ளிக்கிழமை",
      "આવતા અઠવાડિયે શુક્રવારે"]),
    ("next-week-friday-in-script", date(2027, 1, 8),
     ["నెక్స్ట్ వీక్ ఫ్రైడే", "ನೆಕ್ಸ್ಟ್ ವೀಕ್ ಫ್ರೈಡೆ", "നെക്സ്റ്റ് വീക്ക് ഫ്രൈഡേ", "நெக்ஸ்ட் வீக் ஃப்ரைடே", "નેક્સ્ટ વીક ફ્રાઇડે"]),
    ("next-week-friday-mixed", date(2027, 1, 8),
     ["వచ్చే వారం ఫ్రైడే", "ನೆಕ್ಸ್ಟ್ ವೀಕ್ ಶುಕ್ರವಾರ", "അടുത്ത ആഴ്ച ഫ്രൈഡേ", "நெக்ஸ்ட் வீக் வெள்ளிக்கிழமை", "આવતા અઠવાડિયે ફ્રાઇડે"]),
    ("two-days-later", date(2027, 1, 2),
     ["రెండు రోజుల తర్వాత", "ಎರಡು ದಿನಗಳ ನಂತರ", "രണ്ട് ദിവസം കഴിഞ്ഞ്", "இரண்டு நாள் கழித்து", "બે દિવસ પછી"]),
    ("two-days-later-digit", date(2027, 1, 2),
     ["2 రోజుల తర్వాత", "2 ದಿನ ಆದಮೇಲೆ", "2 ദിവസം കഴിഞ്ഞ്", "2 நாட்களுக்கு பிறகு", "2 દિવસ પછી"]),
    ("a-week-later", date(2027, 1, 7),
     ["ఒక వారం తర్వాత", "ಒಂದು ವಾರದ ನಂತರ", "ഒരാഴ്ച കഴിഞ്ഞ്", "ஒரு வாரம் கழித்து", "એક અઠવાડિયા પછી"]),
    ("first-january-in-script", date(2027, 1, 1),
     ["ఫస్ట్ జనవరి", "ಫಸ್ಟ್ ಜನವರಿ", "ഫസ്റ്റ് ജനുവരി", "ஃபர்ஸ்ட் ஜனவரி", "ફર્સ્ટ જાન્યુઆરી"]),
    ("next-months-fifth", date(2027, 1, 5),
     ["వచ్చే నెల 5వ తేదీ", "ಮುಂದಿನ ತಿಂಗಳು 5ನೇ ತಾರೀಖು", "അടുത്ത മാസം 5-ാം തീയതി", "அடுத்த மாதம் 5ஆம் தேதி",
      "આવતા મહિનાની 5 તારીખ"]),
    # read before, and still
    ("monday", date(2027, 1, 4), ["సోమవారం", "ಸೋಮವಾರ", "തിങ്കളാഴ്ച", "திங்கட்கிழமை", "સોમવારે"]),
    ("tomorrow-in-script", date(2027, 1, 1), ["టుమారో", "ಟುಮಾರೋ", "ടുമാറോ", "டுமாரோ", "ટુમોરો"]),
    ("fifth-of-january", date(2027, 1, 5), ["జనవరి 5", "ಜನವರಿ 5", "ജനുവരി 5", "ஜனவரி 5", "5 જાન્યુઆરી"]),
    ("the-fifth", date(2027, 1, 5), ["ఐదో తేదీ", "ಐದನೇ ತಾರೀಖು", "അഞ്ചാം തീയതി", "ஐந்தாம் தேதி", "પાંચમી તારીખ"]),
]

# A limit, an exclusion or a refusal is not the visit day: asked again.
ASKED = [
    ("after-monday", None, ["సోమవారం తర్వాత", "ಸೋಮವಾರದ ನಂತರ", "തിങ്കളാഴ്ചയ്ക്ക് ശേഷം", "திங்கட்கிழமைக்கு பிறகு", "સોમવાર પછી"]),
    ("after-monday-in-script", None, ["మండే తర్వాత", "ಮಂಡೆ ನಂತರ", "മൺഡേ കഴിഞ്ഞ്", "மண்டேக்கு பிறகு", "મંડે પછી"]),
    ("after-monday-latin", None, ["Monday తర్వాత", "Monday ನಂತರ", "Monday ശേഷം", "Monday க்கு பிறகு", "Monday પછી"]),
    ("not-monday-in-script", None, ["మండే వద్దు", "ಮಂಡೆ ಬೇಡ", "മൺഡേ വേണ്ട", "மண்டே வேண்டாம்", "મંડે નહીં"]),
    ("except-monday-in-script", None, ["మండే కాకుండా", "ಮಂಡೆ ಬಿಟ್ಟು", "മൺഡേ ഒഴികെ", "மண்டே தவிர", "મંડે સિવાય"]),
    ("tomorrow-or-the-day-after", None,
     ["రేపు లేదా ఎల్లుండి", "ನಾಳೆ ಅಥವಾ ನಾಡಿದ್ದು", "നാളെ അല്ലെങ്കിൽ മറ്റന്നാൾ", "நாளை அல்லது நாளை மறுநாள்", "કાલે કે પરમ દિવસે"]),
    ("two-or-three-days-later", None,
     ["రెండు మూడు రోజుల తర్వాత", "ಎರಡು ಮೂರು ದಿನಗಳ ನಂತರ", "രണ്ട് മൂന്ന് ദിവസം കഴിഞ്ഞ്", "இரண்டு மூன்று நாள் கழித்து",
      "બે ત્રણ દિવસ પછી"]),
]

TIMES = [
    ("seven-am-in-script", 7 * 60, ["సెవెన్ ఏఎం", "ಸೆವೆನ್ ಎಎಂ", "സെവൻ എഎം", "செவன் ஏஎம்", "સેવન એએમ"]),
    ("7-am-in-script", 7 * 60, ["7 ఏఎం", "7 ಎಎಂ", "7 എഎം", "7 ஏஎம்", "7 એએમ"]),
    ("4-pm-in-script", 16 * 60, ["4 పీఎం", "4 ಪಿಎಂ", "4 പിഎം", "4 பிஎம்", "4 પીએમ"]),
    ("morning-in-script", 7 * 60,
     ["మార్నింగ్ 7 గంటలకు", "ಮಾರ್ನಿಂಗ್ 7 ಗಂಟೆಗೆ", "മോർണിംഗ് 7 മണിക്ക്", "மார்னிங் 7 மணிக்கு", "મોર્નિંગ 7 વાગ્યે"]),
    ("evening-in-script", 17 * 60,
     ["ఈవినింగ్ 5 గంటలకు", "ಈವ್ನಿಂಗ್ 5 ಗಂಟೆಗೆ", "ഈവനിംഗ് 5 മണിക്ക്", "ஈவினிங் 5 மணிக்கு", "ઇવનિંગ 5 વાગ્યે"]),
    ("seven-in-the-morning", 7 * 60,
     ["ఉదయం 7 గంటలకు", "ಬೆಳಿಗ್ಗೆ 7 ಗಂಟೆಗೆ", "രാവിലെ 7 മണിക്ക്", "காலை 7 மணிக்கு", "સવારે 7 વાગ્યે"]),
]


class TestDay:
    @pytest.mark.parametrize("text, expected", cases(DAYS))
    def test_read(self, text, expected):
        found = resolved(text)
        assert found is not None and (found.kind, found.value) == ("ok", expected)

    @pytest.mark.parametrize("text, expected", cases(ASKED))
    def test_asked_again(self, text, expected):
        found = resolved(text)
        assert found is None or found.kind == "unknown"

    @pytest.mark.parametrize("text", [
        "గత సోమవారం", "ಕಳೆದ ಸೋಮವಾರ", "കഴിഞ്ഞ തിങ്കളാഴ്ച", "கடந்த திங்கட்கிழமை", "ગયા સોમવારે", "లాస్ట్ మండే",
    ])
    def test_a_weekday_that_is_over_is_past(self, text):
        found = resolved(text)
        assert (found.kind, found.value) == ("past", date(2026, 12, 28))

    @pytest.mark.parametrize("text", [
        "వచ్చే వారం", "ಮುಂದಿನ ವಾರ", "അടുത്ത ആഴ്ച", "அடுத்த வாரம்", "આવતા અઠવાડિયે", "నెక్స్ట్ వీక్",
    ])
    def test_a_week_alone_is_kept_as_said_and_asked(self, text):
        assert vd.extract_day(text, TODAY) == text
        assert vd.parse_day(text, TODAY).kind == "unknown"

    @pytest.mark.parametrize("text, said", [
        ("సరే, నెక్స్ట్ మండే రండి", "నెక్స్ట్ మండే"),
        ("மண்டேக்கு வாங்க", "மண்டேக்கு"),
        ("നെക്സ്റ്റ് വീക്ക് ഫ്രൈഡേ വരൂ", "നെക്സ്റ്റ് വീക്ക് ഫ്രൈഡേ"),
        ("వచ్చే వారం రండి, శుక్రవారం", "వచ్చే వారం రండి, శుక్రవారం"),
    ])
    def test_what_is_returned_is_what_the_caller_said(self, text, said):
        assert vd.extract_day(text, TODAY) == said

    def test_a_week_said_apart_still_decides_which_friday(self):
        assert resolved("వచ్చే వారం రండి, శుక్రవారం").value == date(2027, 1, 8)

    def test_the_weekday_alone_is_still_its_next_occurrence(self):
        assert resolved("శుక్రవారం").value == date(2027, 1, 1)

    def test_a_week_beside_a_stated_date_adds_nothing(self):
        assert resolved("వచ్చే వారం 5వ తేదీ").value == date(2027, 1, 5)        # as before
        assert resolved("వచ్చే వారం శుక్రవారం 8వ తేదీ").value == date(2027, 1, 8)
        assert resolved("వచ్చే వారం శుక్రవారం 5వ తేదీ") is None                # the 5th is a Tuesday: asked

    def test_the_weekday_that_is_over_is_the_story_beside_the_coming_one(self):
        assert resolved("గత సోమవారం వచ్చారు, ఈ సోమవారం రండి").value == date(2027, 1, 4)

    def test_two_weeks_are_asked(self):
        assert resolved("వచ్చే వారం లేదా ఈ వారం") is None


class TestTime:
    @pytest.mark.parametrize("text, expected", cases(TIMES))
    def test_read(self, text, expected):
        found = clock(text)
        assert found is not None and (found.kind, found.candidates) == ("exact", (expected,))

    @pytest.mark.parametrize("text", [
        "సెవెన్ ఏఎం వద్దు", "7 AM వద్దు", "செவன் ஏஎம் வேண்டாம்", "સેવન એએમ નહીં",
    ])
    def test_a_refused_time_is_asked_again(self, text):
        assert clock(text).kind == "unknown"

    def test_what_is_returned_is_what_the_caller_said(self):
        assert vd.extract_time("నెక్స్ట్ మండే మార్నింగ్ 7 గంటలకు రండి") == "మార్నింగ్ 7 గంటలకు"
        assert vd.extract_time("టుమారో సెవెన్ ఏఎం") == "సెవెన్ ఏఎం"

    @pytest.mark.parametrize("text", ["7 ఏ ఎం", "7 ஏ எம்", "7 એ એમ"])
    def test_the_letters_of_am_said_apart(self, text):
        assert clock(text).candidates == (7 * 60,)

    def test_an_ending_on_the_english_word(self):
        assert clock("મોર્નિંગે 7 વાગ્યે").candidates == (7 * 60,)
        assert clock("మార్నింగ్‌లో 7 గంటలకు").candidates == (7 * 60,)

    def test_half_past_in_english_words_still_needs_morning_or_evening(self):
        assert clock("రేపు టెన్ థర్టీ").kind == "ambiguous"


class TestTheAsk:
    CONFIG = {"type": "future_datetime", "dayVariables": ["visit_day"], "timeVariables": ["visit_time"],
              "normalizedDayVariable": "visit_date_iso", "normalizedTimeVariable": "visit_time_24h"}

    @pytest.mark.parametrize("day, time", [
        ("నెక్స్ట్ మండే", "ఉదయం 7 గంటలకు"), ("ನೆಕ್ಸ್ಟ್ ಮಂಡೆ", "ಸೆವೆನ್ ಎಎಂ"), ("നെക്സ്റ്റ് മൺഡേ", "രാവിലെ 7 മണിക്ക്"),
        ("நெக்ஸ்ட் மண்டே", "மார்னிங் 7 மணிக்கு"), ("નેક્સ્ટ મંડે", "7 એએમ"),
    ])
    def test_accepts_the_answer_and_writes_the_resolved_values(self, day, time):
        slots = {"visit_day": day, "visit_time": time}
        assert vd.validate_ask(self.CONFIG, slots, NOW).ok
        assert (slots["visit_date_iso"], slots["visit_time_24h"]) == ("2027-01-04", "07:00")
        assert (slots["visit_day"], slots["visit_time"]) == (day, time)      # the caller's words are not rewritten

    def test_last_monday_is_a_day_that_has_passed(self):
        verdict = vd.validate_ask(self.CONFIG, {"visit_day": "గత సోమవారం", "visit_time": "ఉదయం 7 గంటలకు"}, NOW)
        assert (verdict.ok, verdict.reason) == (False, "day_past")


class TestSpellings:
    """English words as each script writes them (space-separated per word)."""
    WORDS = {
        "monday": "మండే మండేకి ಮಂಡೆ ಮಂಡೇ മൺഡേ മണ്ടേ மண்டே மன்டே મંડે મન્ડે",
        "tuesday": "ట్యూస్డే ట్యూస్‌డే ಟ್ಯೂಸ್ಡೇ ട്യൂസ്ഡേ டியூஸ்டே ટ્યુઝડે ટ્યૂસડે",
        "wednesday": "వెడ్నెస్డే వెన్స్డే ವೆಡ್ನೆಸ್ಡೇ വെനസ്ഡേ வெட்னஸ்டே વેનસડે",
        "thursday": "థర్స్డే తర్స్డే ಥರ್ಸ್ಡೇ തേഴ്സ്ഡേ தர்ஸ்டே થર્સડે",
        "friday": "ఫ్రైడే ಫ್ರೈಡೇ ഫ്രൈഡേ ஃப்ரைடே ફ્રાઇડે ફ્રાઈડે",
        "saturday": "శాటర్డే ಸ್ಯಾಟರ್ಡೇ സാറ്റർഡേ சாட்டர்டே સેટરડે",
        "sunday": "సండే ಸಂಡೇ സൺഡേ சண்டே સન્ડે",
        "next": "నెక్స్ట్ ನೆಕ್ಸ್ಟ್ നെക്സ്റ്റ് நெக்ஸ்ட் નેક્સ્ટ",
        "week": "వీక్ ವೀಕ್ വീക്ക് வீக் વીક",
        "morning": "మార్నింగ్ ಮಾರ್ನಿಂಗ್ മോർണിംഗ് മോണിങ് மார்னிங் મોર્નિંગ",
        "evening": "ఈవినింగ్ ಈವ್ನಿಂಗ್ ഈവനിംഗ് ஈவினிங் ઇવનિંગ",
        "night": "నైట్ ನೈಟ್ നൈറ്റ് நைட் નાઇટ",
        "am": "ఏఎం ಎಎಂ എഎം ஏஎம் એએમ",
        "pm": "పీఎం ಪಿಎಂ പിഎം பிஎம் પીએમ",
        "seven": "సెవెన్ ಸೆವೆನ್ സെവൻ செவன் સેવન",
        "ten": "టెన్ ಟೆನ್ ടെൻ டென் ટેન",
        "first": "ఫస్ట్ ಫಸ್ಟ್ ഫസ്റ്റ് ஃபர்ஸ்ட் ફર્સ્ટ",
    }

    @pytest.mark.parametrize("word, spelling", [(w, s) for w, group in WORDS.items() for s in group.split()])
    def test_read_as_the_english_word(self, word, spelling):
        assert visit_words.latin(spelling) == word

    @pytest.mark.parametrize("text", [
        "వన", "నెట్ బ్యాంకింగ్", "ఒక లెటర్ పంపండి", "ఒక సెకండ్ ఆగండి",      # forest, net, a letter, one second
        "വൻ വിജയം", "ഏത് ദിവസം", "ഓൺ ചെയ്യൂ",                             # huge, which, on
        "போர்",                                                             # war, not "four"
    ])
    def test_a_word_of_the_language_stays(self, text):
        assert visit_words.latin(text) == text

    @pytest.mark.parametrize("text, minutes", [
        ("എട്ട് മണിക്ക് രാവിലെ", 8 * 60),        # "എട്ട്" is eight in Malayalam, not the English word
    ])
    def test_a_calendar_word_of_the_language_is_read_as_before(self, text, minutes):
        assert clock(text).candidates == (minutes,)

    def test_a_month_of_the_language_keeps_its_own_reading(self):
        assert resolved("జనవరి 5వ తేదీ").value == date(2027, 1, 5)
        assert vd.extract_day("డిసెంబర్‌లో వద్దు, జనవరి 5వ తేదీ", TODAY) is None     # a refusal beside it: asked

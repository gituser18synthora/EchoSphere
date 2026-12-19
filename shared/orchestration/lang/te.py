"""Telugu short replies."""
from shared.orchestration.lang.base import LanguagePack

_AFFIRM = ("అవును", "ఔను", "అవునండి", "సరే", "సరేనండి", "ఓకే", "అలాగే", "హా")

PACK = LanguagePack(
    code="te",
    negative_number_words=frozenset({"మైనస్", "ఋణ"}),
    negation_words=frozenset({"లేదు", "కాదు", "వద్దు", "ledu", "kaadu", "vaddu", "కూడదు", "నిషేధం", "koodadu", "nishedham"}),
    list_conjunctions=frozenset({"లేదా", "మరియు", "leda", "mariyu"}),
    alternative_words=frozenset({"లేదా", "leda"}),
    label="Telugu",
    letters="\u0c00-\u0c7f",
    bare_yes=frozenset({
        "అలాగే", "అలాగేనండి", "అవునండి", "అవునండీ", "అవును", "ఆ", "ఆఁ", "ఎస్", "ఓకె", "ఓకే", "ఔను",
        "కరెక్ట్", "తప్పకుండా", "మంచిది", "యస్", "సరే", "సరేనండి", "సరేనండీ", "హా",
    }),
    bare_no=frozenset({"కాదండి", "కాదు", "నో", "లేదండి", "లేదండీ", "లేదు", "వద్దండి", "వద్దు"}),
    agreement_words=frozenset({"అలాగే", "ఓకె", "ఓకే", "కరెక్ట్", "మంచిది", "సరే", "సరేనండి"}),
    attention_words=frozenset({
        "ఆహా", "ఉమ్", "ఊ", "ఊఁ", "చెప్పండి", "చెప్పు", "నమస్కారం", "నమస్తే", "మ్", "వినండి", "హలో",
        "హల్లో", "హెలో", "హ్మ్",
    }),
    hello_words=frozenset({"హలో", "హల్లో", "హెలో"}),
    greeting_words=frozenset({"నమస్కారం", "నమస్కారమండి", "నమస్తే"}),
    presence_words=frozenset({
        "ఇప్పుడు", "ఉన్నాను", "నాకు", "బాగా", "బాగానే", "మాట", "మాటలు", "మీ", "మీరు", "లైన్లో",
        "లైన్‌లో", "వాయిస్", "వినబడుతోంది", "వినిపిస్తుంది", "వినిపిస్తున్నది", "వినిపిస్తోందండి",
        "వినిపిస్తోంది",
        "అలాగే", "ఓకె", "ఓకే", "సరే", "సరేనండి", "మంచిది",
    }),
    contact_words=frozenset({"వినండి", "హలో", "హల్లో", "హెలో"}),
    thanks_words=frozenset({
        "థాంక్యూ", "థాంక్స్", "థ్యాంక్యూ", "థ్యాంక్స్", "ధన్యవాదం", "ధన్యవాదములు", "ధన్యవాదాలు",
    }),
    farewell_words=frozenset({"ఉంటానండి", "ఉంటాను", "టాటా", "బాయ్", "బై", "వస్తాను"}),
    courtesy_words=frozenset({
        "అండి", "అండీ", "అక్కా", "అన్నా", "గారు", "దయచేసి", "ప్లీజ్", "మేడం", "మేడమ్", "సర్",
        "సార్",
    }),
    fillers=frozenset({"అంటే", "మరి"}),
    hmm_forms=(r"ఊ+", r"ఊఁ", r"హ్మ్+", r"మ్+", r"ఉమ్+"),
    reaction_phrases=(
        (r"థాంక్\s*యూ|థ్యాంక్\s*యూ", "thanks"),
        (r"గుడ్\s*బై|బై\s*బై", "bye"),
    ),
    affirm_tokens=_AFFIRM,
    leading_affirm_tokens=_AFFIRM,
    digits_restart=("మళ్ళీ",),
    no_tokens=("లేదు", "కాదు", "వద్దు", "లేదండి", "కాదండి"),
)

# Native-speaker review sheet: caller words and bot lines (draft of 2026-12-16)

These lists and lines were drafted by the reviewer (an AI model), not by a native speaker. Please mark, per language:
- a word that is wrong, unnatural, or means something else in everyday speech;
- a common word or spelling that is missing (as a caller would say it on a phone call, also English words written in the script);
- a bot line that sounds translated, too formal, or wrong for a phone call. Write the line as you would say it.

The caller words are matched against the speech recognizer's text, so spelling variants matter. The bot lines are spoken by a synthetic voice.

## Telugu (`te`)

### Words a caller says

| Meaning | Words |
| --- | --- |
| Yes (the whole reply means yes) | అలాగే , అలాగేనండి , అవునండి , అవునండీ , అవును , ఆ , ఆఁ , ఎస్ , ఓకె , ఓకే , ఔను , కరెక్ట్ , తప్పకుండా , యస్ , సరే , సరేనండి , సరేనండీ , హా |
| No | కాదండి , కాదు , నో , లేదండి , లేదండీ , లేదు , వద్దండి , వద్దు |
| Agreement (ok, fine) | అలాగే , ఓకె , ఓకే , కరెక్ట్ , మంచిది , సరే , సరేనండి |
| Listening or attention words (hello, tell me, hmm) | ఆహా , ఉమ్ , ఊ , ఊఁ , చెప్పండి , చెప్పు , నమస్కారం , నమస్తే , మ్ , వినండి , హలో , హల్లో , హ్మ్ |
| Contact check (hello? listen) | వినండి , హలో , హల్లో |
| Thanks | థాంక్యూ , థాంక్స్ , థ్యాంక్యూ , థ్యాంక్స్ , ధన్యవాదం , ధన్యవాదములు , ధన్యవాదాలు |
| Goodbye | ఉంటానండి , ఉంటాను , టాటా , బాయ్ , బై , వస్తాను |
| Address and courtesy (sir, madam, please) | అండి , అండీ , అక్కా , అన్నా , గారు , దయచేసి , ప్లీజ్ , మేడం , మేడమ్ , సర్ , సార్ |
| Fillers | అంటే , మరి |
| Hello | హలో , హల్లో , హెలో |
| Greeting at pickup | నమస్కారం , నమస్కారమండి , నమస్తే |
| Words of "I can hear you / your voice is coming" | ఇప్పుడు , ఉన్నాను , నాకు , బాగా , బాగానే , మాట , మాటలు , మీ , మీరు , లైన్లో , లైన్‌లో , వాయిస్ , వినబడుతోంది , వినిపిస్తుంది , వినిపిస్తున్నది , వినిపిస్తోందండి , వినిపిస్తోంది |

### Lines the bot says

| Key | English | Draft |
| --- | --- | --- |
| `language_unsupported` | Sorry, I could not understand that language. I can help you in {languages}. Please continue in one of those. | క్షమించండి, ఆ భాష నాకు అర్థం కాలేదు. నేను {languages} లో మీకు సహాయం చేయగలను. దయచేసి వాటిలో ఒక భాషలో మాట్లాడండి. |
| `clarify` | Sorry, could you tell me a bit more about what you need? | క్షమించండి, మీకు ఏం కావాలో కొంచెం వివరంగా చెప్తారా? |
| `safety` | For your security, please never share card numbers, OTPs or passwords on this call. How else can I help you? | మీ భద్రత కోసం, కార్డ్ నంబర్, OTP లేదా పాస్‌వర్డ్ ఈ కాల్‌లో ఎప్పుడూ చెప్పకండి. ఇంకేమైనా సహాయం కావాలా? |
| `error` | I'm sorry, something went wrong on my end. Could you say that again? | క్షమించండి, నా వైపు ఏదో పొరపాటు జరిగింది. దయచేసి మళ్ళీ చెప్తారా? |
| `kb_miss` | I couldn't find that in the information I have. Would you like me to connect you with a human agent? | క్షమించండి, ఆ సమాచారం నా దగ్గర లేదు. మిమ్మల్ని మా ఏజెంట్‌కి కనెక్ట్ చేయమంటారా? |
| `handoff` | I understand — let me connect you with a human agent. Please hold on. | సరే, మిమ్మల్ని మా ఏజెంట్‌కి కనెక్ట్ చేస్తున్నాను. దయచేసి లైన్‌లో ఉండండి. |
| `hangup_ack` | Alright, ending the call now. Goodbye! | సరే, కాల్ ముగిస్తున్నాను. ధన్యవాదాలు. |
| `dnc_ack` | Understood — this number will be marked do-not-call and you won't be contacted again. Goodbye. | సరే — ఈ నంబర్‌ను డూ-నాట్-కాల్ జాబితాలో చేరుస్తాము, మీకు మళ్ళీ కాల్ రాదు. ధన్యవాదాలు. |
| `silence_check_1` | Hello, can you hear me? | హలో, నా మాట వినిపిస్తోందా? |
| `silence_check_2` | Hello, are you still there? | హలో, మీరు లైన్‌లో ఉన్నారా? |
| `silence_check_3` | Are you still on the line? I am here whenever you are ready. | మీరు ఇంకా లైన్‌లో ఉన్నారా? మీరు చెప్పండి, నేను ఇక్కడే ఉన్నాను. |
| `silence_close` | It seems you are unable to talk right now. I will connect with you later. Goodbye! | మీరు ఇప్పుడు మాట్లాడలేకపోతున్నట్టున్నారు. మేము మిమ్మల్ని తర్వాత సంప్రదిస్తాము. ధన్యవాదాలు! |
| `hold_ack` | Sure, I am on the line. Take your time. | తప్పకుండా, నేను లైన్‌లోనే ఉన్నాను. |
| `hold_checkin` | I am still on the line. Please tell me when you are ready. | నేను లైన్‌లోనే ఉన్నాను. మీరు సిద్ధమైనప్పుడు చెప్పండి. |
| `repeat_none` | I haven't said anything yet. | నేను ఇంకా ఏమీ చెప్పలేదు. |
| `slower_ack` | Of course, I'll slow down. What would you like to know? | సరే, నెమ్మదిగా చెప్తాను. చెప్పండి, మీకు ఏం తెలుసుకోవాలి? |
| `ack` | Alright. | సరే. |
| `wf_retry_prefix` | Sorry, I didn't catch that. | క్షమించండి, నాకు సరిగ్గా వినిపించలేదు. |
| `wf_more_detail` | Could you tell me a bit more? | కొంచెం వివరంగా చెప్తారా? |
| `wf_identifier_confirm` | I heard your {label} as {value}. Is that correct? Please say yes or no. | మీ {label} {value} అని విన్నాను. ఇది సరైనదేనా? దయచేసి అవును లేదా కాదు అని చెప్పండి. |
| `wf_phone_recapture` | Please repeat your complete phone number slowly. | దయచేసి మీ పూర్తి ఫోన్ నంబర్ నెమ్మదిగా మళ్ళీ చెప్పండి. |
| `wf_identifier_recapture` | Please repeat your complete ID slowly, including any letters. | దయచేసి మీ పూర్తి ID ని, అక్షరాలతో సహా, నెమ్మదిగా మళ్ళీ చెప్పండి. |
| `wf_digits_partial` | Okay, I have noted the digits so far — please continue. | సరే, ఇప్పటివరకు చెప్పిన అంకెలు నోట్ చేసుకున్నాను — కొనసాగించండి. |
| `wf_digits_partial_count` | I have noted {count} digits so far — please continue. | ఇప్పటివరకు {count} అంకెలు నోట్ చేసుకున్నాను — కొనసాగించండి. |
| `wf_digits_restart` | Okay, let's start over — please tell me the complete number again. | సరే, మళ్ళీ మొదటి నుంచి మొదలుపెడదాం — దయచేసి పూర్తి నంబర్ మళ్ళీ చెప్పండి. |
| `wf_digits_none` | I haven't noted any digits yet — please tell me the number. | నేను ఇంకా ఏ అంకెలూ నోట్ చేసుకోలేదు — దయచేసి నంబర్ చెప్పండి. |
| `wf_digits_readback` | So far I have noted {count} digits: {digits}. Please continue, or say 'start again' to restart. | ఇప్పటివరకు {count} అంకెలు నోట్ చేసుకున్నాను: {digits}. దయచేసి కొనసాగించండి, లేదా మళ్ళీ మొదలుపెట్టడానికి 'మళ్ళీ' అని చెప్పండి. |
| `wf_digits_readback_masked` | So far I have noted {count} digits, ending in {digits}. Please continue, or say 'start again' to restart. | ఇప్పటివరకు {count} అంకెలు నోట్ చేసుకున్నాను, చివరి అంకెలు {digits}. దయచేసి కొనసాగించండి, లేదా మళ్ళీ మొదలుపెట్టడానికి 'మళ్ళీ' అని చెప్పండి. |
| `wf_digits_overflow` | That has more digits than this number can have — let's start over. Please tell me the complete number once again. | ఈ నంబర్‌లో ఉండాల్సిన దానికంటే ఎక్కువ అంకెలు వచ్చాయి — మళ్ళీ మొదలుపెడదాం. దయచేసి పూర్తి నంబర్ ఇంకోసారి చెప్పండి. |
| `wf_repeat` | Could you repeat that? | దయచేసి మళ్ళీ చెప్తారా? |
| `wf_how_help` | How can I help you today? | చెప్పండి, నేను మీకు ఏ సహాయం చేయగలను? |
| `wf_anything_else` | Is there anything else I can help you with? | ఇంకేమైనా సహాయం కావాలా? |
| `wf_kb_miss` | I couldn't find that in the information I have. | క్షమించండి, ఆ సమాచారం నా దగ్గర లేదు. |
| `wf_handover` | I'm having trouble capturing that. Let me connect you with an agent. | ఇది నోట్ చేసుకోవడంలో ఇబ్బంది అవుతోంది. మిమ్మల్ని మా ఏజెంట్‌కి కనెక్ట్ చేస్తున్నాను. |
| `wf_error` | Something went wrong with this flow. Let me connect you with an agent. | ఏదో పొరపాటు జరిగింది. మిమ్మల్ని మా ఏజెంట్‌కి కనెక్ట్ చేస్తున్నాను. |
| `wf_missing` | I'm sorry — I can't start that flow right now. Let me connect you with an agent. | క్షమించండి, ఇది ఇప్పుడు చేయలేకపోతున్నాను. మిమ్మల్ని మా ఏజెంట్‌కి కనెక్ట్ చేస్తున్నాను. |
| `wf_timeout` | I'm sorry, that took longer than expected. Let me connect you with an agent. | క్షమించండి, అనుకున్నదానికంటే ఎక్కువ సమయం పట్టింది. మిమ్మల్ని మా ఏజెంట్‌కి కనెక్ట్ చేస్తున్నాను. |
| `entry_retry_prefix` | Sorry, I couldn't understand that. | క్షమించండి, నాకు అర్థం కాలేదు. |

## Marathi (`mr`)

### Words a caller says

| Meaning | Words |
| --- | --- |
| Yes (the whole reply means yes) | चालेल , नक्की , बरं , बरे , व्हय , होय |
| No | नको , नाय , नाही , नाहीये |
| Agreement (ok, fine) | चालेल , बरं , बरे |
| Listening or attention words (hello, tell me, hmm) | ऐका , सांगा |
| Contact check (hello? listen) | ऐका |
| Thanks | आभारी , थँक्यू , थँक्स , थॅंक्यू , थॅंक्स |
| Goodbye | ठेवते , ठेवतो |
| Address and courtesy (sir, madam, please) | काका , काकू , ताई , दादा , मॅडम , साहेब |
| "is" after a yes word (as in "ok it is") | आहे , आहेत |
| Lead-in words | चला |
| Hello | हॅलो , हेलो |
| Greeting at pickup | नमस्कार |
| Words of "I can hear you / your voice is coming" | आता , आवाज , ऐकू , तुमचा , मला , येत , येतंय , येतय , येतोय , लाईनवर , व्यवस्थित , स्पष्ट |

### Lines the bot says

| Key | English | Draft |
| --- | --- | --- |
| `language_unsupported` | Sorry, I could not understand that language. I can help you in {languages}. Please continue in one of those. | माफ करा, ती भाषा मला समजली नाही. {languages} मध्ये तुमची मदत करता येईल. कृपया त्यापैकी एका भाषेत बोला. |
| `clarify` | Sorry, could you tell me a bit more about what you need? | माफ करा, तुम्हाला काय हवं आहे ते थोडं सविस्तर सांगाल का? |
| `safety` | For your security, please never share card numbers, OTPs or passwords on this call. How else can I help you? | तुमच्या सुरक्षेसाठी, कार्ड नंबर, OTP किंवा पासवर्ड या कॉलवर कधीही सांगू नका. आणखी काही मदत हवी आहे का? |
| `error` | I'm sorry, something went wrong on my end. Could you say that again? | माफ करा, माझ्याकडून काहीतरी चूक झाली. कृपया पुन्हा सांगाल का? |
| `kb_miss` | I couldn't find that in the information I have. Would you like me to connect you with a human agent? | माफ करा, ही माहिती माझ्याकडे नाही. तुम्हाला आमच्या एजंटशी बोलायचं आहे का? |
| `handoff` | I understand — let me connect you with a human agent. Please hold on. | ठीक आहे, तुम्हाला आमच्या एजंटशी जोडत आहे. कृपया लाईनवर राहा. |
| `hangup_ack` | Alright, ending the call now. Goodbye! | ठीक आहे, कॉल बंद करत आहे. धन्यवाद. |
| `dnc_ack` | Understood — this number will be marked do-not-call and you won't be contacted again. Goodbye. | ठीक आहे — हा नंबर डू-नॉट-कॉल यादीत टाकला जाईल आणि तुम्हाला पुन्हा कॉल केला जाणार नाही. धन्यवाद. |
| `silence_check_1` | Hello, can you hear me? | हॅलो, माझा आवाज येतोय का? |
| `silence_check_2` | Hello, are you still there? | हॅलो, तुम्ही लाईनवर आहात का? |
| `silence_check_3` | Are you still on the line? I am here whenever you are ready. | तुम्ही अजून लाईनवर आहात का? तुम्ही बोला, मी इथेच आहे. |
| `silence_close` | It seems you are unable to talk right now. I will connect with you later. Goodbye! | असं दिसतंय की तुम्हाला आत्ता बोलता येत नाहीये. आम्ही तुम्हाला नंतर संपर्क करू. धन्यवाद! |
| `hold_ack` | Sure, I am on the line. Take your time. | हो नक्कीच, मी लाईनवर आहे. |
| `hold_checkin` | I am still on the line. Please tell me when you are ready. | मी लाईनवरच आहे. तुम्ही तयार झालात की सांगा. |
| `repeat_none` | I haven't said anything yet. | मी अजून काहीच सांगितलेलं नाही. |
| `slower_ack` | Of course, I'll slow down. What would you like to know? | ठीक आहे, आता सावकाश बोलूया. सांगा, तुम्हाला काय जाणून घ्यायचं आहे? |
| `ack` | Alright. | ठीक आहे. |
| `wf_retry_prefix` | Sorry, I didn't catch that. | माफ करा, मला नीट ऐकू आलं नाही. |
| `wf_more_detail` | Could you tell me a bit more? | थोडं सविस्तर सांगाल का? |
| `wf_identifier_confirm` | I heard your {label} as {value}. Is that correct? Please say yes or no. | मी तुमचा {label} {value} असा ऐकला. हे बरोबर आहे का? कृपया हो किंवा नाही सांगा. |
| `wf_phone_recapture` | Please repeat your complete phone number slowly. | कृपया तुमचा पूर्ण फोन नंबर सावकाश पुन्हा सांगा. |
| `wf_identifier_recapture` | Please repeat your complete ID slowly, including any letters. | कृपया तुमचा पूर्ण ID, अक्षरांसह, सावकाश पुन्हा सांगा. |
| `wf_digits_partial` | Okay, I have noted the digits so far — please continue. | ठीक आहे, आत्तापर्यंतचे अंक नोट केले आहेत — पुढे सांगा. |
| `wf_digits_partial_count` | I have noted {count} digits so far — please continue. | आत्तापर्यंत {count} अंक नोट केले आहेत — पुढे सांगा. |
| `wf_digits_restart` | Okay, let's start over — please tell me the complete number again. | ठीक आहे, पुन्हा सुरुवात करूया — कृपया पूर्ण नंबर परत सांगा. |
| `wf_digits_none` | I haven't noted any digits yet — please tell me the number. | मी अजून एकही अंक नोट केलेला नाही — कृपया नंबर सांगा. |
| `wf_digits_readback` | So far I have noted {count} digits: {digits}. Please continue, or say 'start again' to restart. | आत्तापर्यंत {count} अंक नोट केले आहेत: {digits}. कृपया पुढे सांगा, किंवा पुन्हा सुरू करण्यासाठी 'पुन्हा' म्हणा. |
| `wf_digits_readback_masked` | So far I have noted {count} digits, ending in {digits}. Please continue, or say 'start again' to restart. | आत्तापर्यंत {count} अंक नोट केले आहेत, शेवटचे अंक {digits}. कृपया पुढे सांगा, किंवा पुन्हा सुरू करण्यासाठी 'पुन्हा' म्हणा. |
| `wf_digits_overflow` | That has more digits than this number can have — let's start over. Please tell me the complete number once again. | या नंबरमध्ये असायला हवेत त्यापेक्षा जास्त अंक झाले — पुन्हा सुरुवात करूया. कृपया पूर्ण नंबर पुन्हा एकदा सांगा. |
| `wf_repeat` | Could you repeat that? | कृपया पुन्हा सांगाल का? |
| `wf_how_help` | How can I help you today? | सांगा, मी तुमची काय मदत करू? |
| `wf_anything_else` | Is there anything else I can help you with? | आणखी काही मदत हवी आहे का? |
| `wf_kb_miss` | I couldn't find that in the information I have. | माफ करा, ही माहिती माझ्याकडे नाही. |
| `wf_handover` | I'm having trouble capturing that. Let me connect you with an agent. | हे नोट करण्यात अडचण येत आहे. तुम्हाला आमच्या एजंटशी जोडत आहे. |
| `wf_error` | Something went wrong with this flow. Let me connect you with an agent. | काहीतरी चूक झाली आहे. तुम्हाला आमच्या एजंटशी जोडत आहे. |
| `wf_missing` | I'm sorry — I can't start that flow right now. Let me connect you with an agent. | माफ करा, हे आत्ता सुरू करता येत नाहीये. तुम्हाला आमच्या एजंटशी जोडत आहे. |
| `wf_timeout` | I'm sorry, that took longer than expected. Let me connect you with an agent. | माफ करा, अपेक्षेपेक्षा जास्त वेळ लागला. तुम्हाला आमच्या एजंटशी जोडत आहे. |
| `entry_retry_prefix` | Sorry, I couldn't understand that. | माफ करा, मला समजलं नाही. |

## Gujarati (`gu`)

### Words a caller says

| Meaning | Words |
| --- | --- |
| Yes (the whole reply means yes) | ઓકે , ચાલશે , ચોક્કસ , જી , ઠીક , પાક્કું , બરાબર , ભલે , યસ , સારુ , સારું , હા , હાજી , હોવે |
| No | નથી , નહિ , નહીં , ના , નો |
| Agreement (ok, fine) | ઓકે , ચાલશે , ઠીક , બરાબર , ભલે , સારુ , સારું |
| Listening or attention words (hello, tell me, hmm) | કહો , નમસ્કાર , નમસ્તે , બોલો , સાંભળો , હં , હમ , હમ્મ , હલો , હેલો , હેલ્લો |
| Contact check (hello? listen) | સાંભળો , હલો , હેલો , હેલ્લો |
| Thanks | આભાર , થેન્ક્યુ , થેન્ક્યૂ , થેન્ક્સ , ધન્યવાદ |
| Goodbye | આવજો , ટાટા , બાય |
| Address and courtesy (sir, madam, please) | કૃપા , પ્લીઝ , બેન , ભાઈ , મેડમ , સર , સાહેબ |
| "is" after a yes word (as in "ok it is") | છે |
| Returned greeting or farewell | અચ્છા , કૃષ્ણ , જય , શ્રી |
| Hello | હલો , હેલો , હેલ્લો |
| Greeting at pickup | નમસ્કાર , નમસ્તે |
| Words of "I can hear you / your voice is coming" | અવાજ , આવે , છું , તમારો , પર , બરાબર , મને , લાઇન , સંભળાય , સાંભળું , હવે |

### Lines the bot says

| Key | English | Draft |
| --- | --- | --- |
| `language_unsupported` | Sorry, I could not understand that language. I can help you in {languages}. Please continue in one of those. | માફ કરશો, એ ભાષા મને સમજાઈ નહીં. હું {languages} માં તમારી મદદ કરી શકું છું. કૃપા કરીને એમાંથી કોઈ એક ભાષામાં બોલો. |
| `clarify` | Sorry, could you tell me a bit more about what you need? | માફ કરશો, તમારે શું જોઈએ છે એ થોડું વિગતે કહેશો? |
| `safety` | For your security, please never share card numbers, OTPs or passwords on this call. How else can I help you? | તમારી સુરક્ષા માટે, કાર્ડ નંબર, OTP કે પાસવર્ડ આ કૉલ પર ક્યારેય ન જણાવશો. બીજી કોઈ મદદ જોઈએ છે? |
| `error` | I'm sorry, something went wrong on my end. Could you say that again? | માફ કરશો, મારી તરફથી કંઈક ગરબડ થઈ. કૃપા કરીને ફરીથી કહેશો? |
| `kb_miss` | I couldn't find that in the information I have. Would you like me to connect you with a human agent? | માફ કરશો, એ માહિતી મારી પાસે નથી. તમારે અમારા એજન્ટ સાથે વાત કરવી છે? |
| `handoff` | I understand — let me connect you with a human agent. Please hold on. | ઠીક છે, તમને અમારા એજન્ટ સાથે જોડી રહ્યા છીએ. કૃપા કરીને લાઇન પર રહેજો. |
| `hangup_ack` | Alright, ending the call now. Goodbye! | ઠીક છે, કૉલ બંધ કરીએ છીએ. આભાર. |
| `dnc_ack` | Understood — this number will be marked do-not-call and you won't be contacted again. Goodbye. | ઠીક છે — આ નંબર ડુ-નૉટ-કૉલ યાદીમાં મૂકી દેવામાં આવશે અને તમને ફરી કૉલ નહીં આવે. આભાર. |
| `silence_check_1` | Hello, can you hear me? | હેલો, મારો અવાજ સંભળાય છે? |
| `silence_check_2` | Hello, are you still there? | હેલો, તમે લાઇન પર છો? |
| `silence_check_3` | Are you still on the line? I am here whenever you are ready. | તમે હજી લાઇન પર છો? તમે બોલો, હું અહીં જ છું. |
| `silence_close` | It seems you are unable to talk right now. I will connect with you later. Goodbye! | લાગે છે કે તમે અત્યારે વાત નથી કરી શકતા. અમે તમારો પછીથી સંપર્ક કરીશું. આભાર! |
| `hold_ack` | Sure, I am on the line. Take your time. | જી ચોક્કસ, હું લાઇન પર છું. |
| `hold_checkin` | I am still on the line. Please tell me when you are ready. | હું લાઇન પર જ છું. તમે તૈયાર હો ત્યારે કહેજો. |
| `repeat_none` | I haven't said anything yet. | મેં હજી સુધી કંઈ કહ્યું નથી. |
| `slower_ack` | Of course, I'll slow down. What would you like to know? | ઠીક છે, હવે ધીમેથી કહું છું. કહો, તમારે શું જાણવું છે? |
| `ack` | Alright. | ઠીક છે. |
| `wf_retry_prefix` | Sorry, I didn't catch that. | માફ કરશો, મને બરાબર સંભળાયું નહીં. |
| `wf_more_detail` | Could you tell me a bit more? | થોડું વિગતે કહેશો? |
| `wf_identifier_confirm` | I heard your {label} as {value}. Is that correct? Please say yes or no. | મેં તમારો {label} {value} સાંભળ્યો છે. એ બરાબર છે? કૃપા કરીને હા કે ના કહો. |
| `wf_phone_recapture` | Please repeat your complete phone number slowly. | કૃપા કરીને તમારો આખો ફોન નંબર ધીમેથી ફરી કહો. |
| `wf_identifier_recapture` | Please repeat your complete ID slowly, including any letters. | કૃપા કરીને તમારો આખો ID, અક્ષરો સાથે, ધીમેથી ફરી કહો. |
| `wf_digits_partial` | Okay, I have noted the digits so far — please continue. | ઠીક છે, અત્યાર સુધીના આંકડા નોંધી લીધા છે — આગળ કહો. |
| `wf_digits_partial_count` | I have noted {count} digits so far — please continue. | અત્યાર સુધીમાં {count} આંકડા નોંધ્યા છે — આગળ કહો. |
| `wf_digits_restart` | Okay, let's start over — please tell me the complete number again. | ઠીક છે, ફરીથી શરૂ કરીએ — કૃપા કરીને આખો નંબર ફરી કહો. |
| `wf_digits_none` | I haven't noted any digits yet — please tell me the number. | મેં હજી એક પણ આંકડો નોંધ્યો નથી — કૃપા કરીને નંબર કહો. |
| `wf_digits_readback` | So far I have noted {count} digits: {digits}. Please continue, or say 'start again' to restart. | અત્યાર સુધીમાં {count} આંકડા નોંધ્યા છે: {digits}. કૃપા કરીને આગળ કહો, અથવા ફરી શરૂ કરવા 'ફરીથી' કહો. |
| `wf_digits_readback_masked` | So far I have noted {count} digits, ending in {digits}. Please continue, or say 'start again' to restart. | અત્યાર સુધીમાં {count} આંકડા નોંધ્યા છે, છેલ્લા આંકડા {digits}. કૃપા કરીને આગળ કહો, અથવા ફરી શરૂ કરવા 'ફરીથી' કહો. |
| `wf_digits_overflow` | That has more digits than this number can have — let's start over. Please tell me the complete number once again. | આ નંબરમાં હોવા જોઈએ એના કરતાં વધારે આંકડા થઈ ગયા — ફરીથી શરૂ કરીએ. કૃપા કરીને આખો નંબર ફરી એક વાર કહો. |
| `wf_repeat` | Could you repeat that? | કૃપા કરીને ફરીથી કહેશો? |
| `wf_how_help` | How can I help you today? | કહો, હું તમારી શું મદદ કરી શકું? |
| `wf_anything_else` | Is there anything else I can help you with? | બીજી કોઈ મદદ જોઈએ છે? |
| `wf_kb_miss` | I couldn't find that in the information I have. | માફ કરશો, એ માહિતી મારી પાસે નથી. |
| `wf_handover` | I'm having trouble capturing that. Let me connect you with an agent. | આ નોંધવામાં તકલીફ પડી રહી છે. તમને અમારા એજન્ટ સાથે જોડી રહ્યા છીએ. |
| `wf_error` | Something went wrong with this flow. Let me connect you with an agent. | કંઈક ગરબડ થઈ છે. તમને અમારા એજન્ટ સાથે જોડી રહ્યા છીએ. |
| `wf_missing` | I'm sorry — I can't start that flow right now. Let me connect you with an agent. | માફ કરશો, આ અત્યારે શરૂ નથી થઈ શકતું. તમને અમારા એજન્ટ સાથે જોડી રહ્યા છીએ. |
| `wf_timeout` | I'm sorry, that took longer than expected. Let me connect you with an agent. | માફ કરશો, ધાર્યા કરતાં વધારે સમય લાગ્યો. તમને અમારા એજન્ટ સાથે જોડી રહ્યા છીએ. |
| `entry_retry_prefix` | Sorry, I couldn't understand that. | માફ કરશો, મને સમજાયું નહીં. |

## Punjabi (`pa`)

### Words a caller says

| Meaning | Words |
| --- | --- |
| Yes (the whole reply means yes) | ਆਹੋ , ਓਕੇ , ਚੰਗਾ , ਜ਼ਰੂਰ , ਜੀ , ਠੀਕ , ਬਿਲਕੁਲ , ਸਹੀ , ਹਾਂ , ਹਾਂਜੀ |
| No | ਨਹੀ , ਨਹੀਂ , ਨਾ , ਨੋ |
| Agreement (ok, fine) | ਓਕੇ , ਚੰਗਾ , ਠੀਕ , ਸਹੀ |
| Listening or attention words (hello, tell me, hmm) | ਦੱਸੋ , ਨਮਸਤੇ , ਬੋਲੋ , ਸੁਣੋ , ਹਮ , ਹੂੰ , ਹੇਲੋ , ਹੈਲੋ |
| Contact check (hello? listen) | ਸੁਣੋ , ਹੇਲੋ , ਹੈਲੋ |
| Thanks | ਥੈਂਕਸ , ਧੰਨਵਾਦ , ਮਿਹਰਬਾਨੀ , ਮੇਹਰਬਾਨੀ , ਸ਼ੁਕਰੀਆ |
| Goodbye | ਬਾਈ , ਬਾਏ |
| Address and courtesy (sir, madam, please) | ਕਿਰਪਾ , ਜੀ , ਪਲੀਜ਼ , ਭਾਜੀ , ਮੈਡਮ , ਵੀਰ , ਸਰ |
| "is" after a yes word (as in "ok it is") | ਏ , ਹਨ , ਹੈ |
| Polite particle | ਜੀ |
| Returned greeting or farewell | ਅੱਛਾ |
| Hello | ਹਲੋ , ਹੇਲੋ , ਹੈਲੋ |
| Greeting at pickup | ਅਕਾਲ , ਨਮਸਕਾਰ , ਨਮਸਤੇ , ਸਤ , ਸਤਿ , ਸ੍ਰੀ |
| Words of "I can hear you / your voice is coming" | ਆ , ਆਵਾਜ਼ , ਤੁਹਾਡੀ , ਤੇ , ਦੇ , ਮੈਨੂੰ , ਰਹੀ , ਰਹੇ , ਰਿਹਾ , ਲਾਈਨ , ਸੁਣ , ਸੁਣਾਈ , ਹੁਣ |

### Lines the bot says

| Key | English | Draft |
| --- | --- | --- |
| `language_unsupported` | Sorry, I could not understand that language. I can help you in {languages}. Please continue in one of those. | ਮਾਫ਼ ਕਰਨਾ, ਉਹ ਭਾਸ਼ਾ ਮੈਨੂੰ ਸਮਝ ਨਹੀਂ ਆਈ। {languages} ਵਿੱਚ ਤੁਹਾਡੀ ਮਦਦ ਹੋ ਸਕਦੀ ਹੈ। ਕਿਰਪਾ ਕਰਕੇ ਉਨ੍ਹਾਂ ਵਿੱਚੋਂ ਕਿਸੇ ਇੱਕ ਭਾਸ਼ਾ ਵਿੱਚ ਬੋਲੋ। |
| `clarify` | Sorry, could you tell me a bit more about what you need? | ਮਾਫ਼ ਕਰਨਾ, ਤੁਹਾਨੂੰ ਕੀ ਚਾਹੀਦਾ ਹੈ, ਥੋੜ੍ਹਾ ਹੋਰ ਦੱਸੋਗੇ? |
| `safety` | For your security, please never share card numbers, OTPs or passwords on this call. How else can I help you? | ਤੁਹਾਡੀ ਸੁਰੱਖਿਆ ਲਈ, ਕਾਰਡ ਨੰਬਰ, OTP ਜਾਂ ਪਾਸਵਰਡ ਇਸ ਕਾਲ 'ਤੇ ਕਦੇ ਨਾ ਦੱਸੋ। ਹੋਰ ਕੋਈ ਮਦਦ ਚਾਹੀਦੀ ਹੈ? |
| `error` | I'm sorry, something went wrong on my end. Could you say that again? | ਮਾਫ਼ ਕਰਨਾ, ਮੇਰੇ ਵੱਲੋਂ ਕੁਝ ਗੜਬੜ ਹੋ ਗਈ। ਕਿਰਪਾ ਕਰਕੇ ਦੁਬਾਰਾ ਦੱਸੋਗੇ? |
| `kb_miss` | I couldn't find that in the information I have. Would you like me to connect you with a human agent? | ਮਾਫ਼ ਕਰਨਾ, ਇਹ ਜਾਣਕਾਰੀ ਮੇਰੇ ਕੋਲ ਨਹੀਂ ਹੈ। ਕੀ ਤੁਸੀਂ ਸਾਡੇ ਏਜੰਟ ਨਾਲ ਗੱਲ ਕਰਨੀ ਚਾਹੁੰਦੇ ਹੋ? |
| `handoff` | I understand — let me connect you with a human agent. Please hold on. | ਠੀਕ ਹੈ, ਤੁਹਾਨੂੰ ਸਾਡੇ ਏਜੰਟ ਨਾਲ ਜੋੜਿਆ ਜਾ ਰਿਹਾ ਹੈ। ਕਿਰਪਾ ਕਰਕੇ ਲਾਈਨ 'ਤੇ ਰਹੋ। |
| `hangup_ack` | Alright, ending the call now. Goodbye! | ਠੀਕ ਹੈ, ਕਾਲ ਬੰਦ ਕੀਤੀ ਜਾ ਰਹੀ ਹੈ। ਧੰਨਵਾਦ। |
| `dnc_ack` | Understood — this number will be marked do-not-call and you won't be contacted again. Goodbye. | ਠੀਕ ਹੈ — ਇਹ ਨੰਬਰ ਡੂ-ਨਾਟ-ਕਾਲ ਸੂਚੀ ਵਿੱਚ ਪਾ ਦਿੱਤਾ ਜਾਵੇਗਾ ਅਤੇ ਤੁਹਾਨੂੰ ਦੁਬਾਰਾ ਕਾਲ ਨਹੀਂ ਕੀਤੀ ਜਾਵੇਗੀ। ਧੰਨਵਾਦ। |
| `silence_check_1` | Hello, can you hear me? | ਹੈਲੋ, ਮੇਰੀ ਆਵਾਜ਼ ਆ ਰਹੀ ਹੈ? |
| `silence_check_2` | Hello, are you still there? | ਹੈਲੋ, ਤੁਸੀਂ ਲਾਈਨ 'ਤੇ ਹੋ? |
| `silence_check_3` | Are you still on the line? I am here whenever you are ready. | ਕੀ ਤੁਸੀਂ ਅਜੇ ਵੀ ਲਾਈਨ 'ਤੇ ਹੋ? ਤੁਸੀਂ ਬੋਲੋ, ਮੈਂ ਇੱਥੇ ਹੀ ਹਾਂ। |
| `silence_close` | It seems you are unable to talk right now. I will connect with you later. Goodbye! | ਲੱਗਦਾ ਹੈ ਤੁਸੀਂ ਇਸ ਵੇਲੇ ਗੱਲ ਨਹੀਂ ਕਰ ਪਾ ਰਹੇ। ਅਸੀਂ ਤੁਹਾਡੇ ਨਾਲ ਬਾਅਦ ਵਿੱਚ ਸੰਪਰਕ ਕਰਾਂਗੇ। ਧੰਨਵਾਦ! |
| `hold_ack` | Sure, I am on the line. Take your time. | ਜੀ ਬਿਲਕੁਲ, ਮੈਂ ਲਾਈਨ 'ਤੇ ਹਾਂ। |
| `hold_checkin` | I am still on the line. Please tell me when you are ready. | ਜੀ, ਮੈਂ ਲਾਈਨ 'ਤੇ ਹੀ ਹਾਂ। ਜਦੋਂ ਤੁਸੀਂ ਤਿਆਰ ਹੋਵੋ, ਦੱਸ ਦੇਣਾ। |
| `repeat_none` | I haven't said anything yet. | ਮੈਂ ਅਜੇ ਤੱਕ ਕੁਝ ਨਹੀਂ ਕਿਹਾ। |
| `slower_ack` | Of course, I'll slow down. What would you like to know? | ਠੀਕ ਹੈ, ਹੁਣ ਹੌਲੀ ਦੱਸਦੇ ਹਾਂ। ਦੱਸੋ, ਤੁਸੀਂ ਕੀ ਜਾਣਨਾ ਚਾਹੁੰਦੇ ਹੋ? |
| `ack` | Alright. | ਠੀਕ ਹੈ। |
| `wf_retry_prefix` | Sorry, I didn't catch that. | ਮਾਫ਼ ਕਰਨਾ, ਮੈਨੂੰ ਠੀਕ ਤਰ੍ਹਾਂ ਸੁਣਿਆ ਨਹੀਂ। |
| `wf_more_detail` | Could you tell me a bit more? | ਥੋੜ੍ਹਾ ਹੋਰ ਦੱਸੋਗੇ? |
| `wf_identifier_confirm` | I heard your {label} as {value}. Is that correct? Please say yes or no. | ਮੈਂ ਤੁਹਾਡਾ {label} {value} ਸੁਣਿਆ ਹੈ। ਕੀ ਇਹ ਠੀਕ ਹੈ? ਕਿਰਪਾ ਕਰਕੇ ਹਾਂ ਜਾਂ ਨਾ ਵਿੱਚ ਦੱਸੋ। |
| `wf_phone_recapture` | Please repeat your complete phone number slowly. | ਕਿਰਪਾ ਕਰਕੇ ਆਪਣਾ ਪੂਰਾ ਫ਼ੋਨ ਨੰਬਰ ਹੌਲੀ-ਹੌਲੀ ਦੁਬਾਰਾ ਦੱਸੋ। |
| `wf_identifier_recapture` | Please repeat your complete ID slowly, including any letters. | ਕਿਰਪਾ ਕਰਕੇ ਆਪਣਾ ਪੂਰਾ ID, ਅੱਖਰਾਂ ਸਮੇਤ, ਹੌਲੀ-ਹੌਲੀ ਦੁਬਾਰਾ ਦੱਸੋ। |
| `wf_digits_partial` | Okay, I have noted the digits so far — please continue. | ਠੀਕ ਹੈ, ਹੁਣ ਤੱਕ ਦੇ ਅੰਕ ਨੋਟ ਕਰ ਲਏ ਹਨ — ਅੱਗੇ ਦੱਸੋ। |
| `wf_digits_partial_count` | I have noted {count} digits so far — please continue. | ਹੁਣ ਤੱਕ {count} ਅੰਕ ਨੋਟ ਕੀਤੇ ਹਨ — ਅੱਗੇ ਦੱਸੋ। |
| `wf_digits_restart` | Okay, let's start over — please tell me the complete number again. | ਠੀਕ ਹੈ, ਦੁਬਾਰਾ ਸ਼ੁਰੂ ਕਰਦੇ ਹਾਂ — ਕਿਰਪਾ ਕਰਕੇ ਪੂਰਾ ਨੰਬਰ ਫਿਰ ਦੱਸੋ। |
| `wf_digits_none` | I haven't noted any digits yet — please tell me the number. | ਮੈਂ ਅਜੇ ਕੋਈ ਅੰਕ ਨੋਟ ਨਹੀਂ ਕੀਤਾ — ਕਿਰਪਾ ਕਰਕੇ ਨੰਬਰ ਦੱਸੋ। |
| `wf_digits_readback` | So far I have noted {count} digits: {digits}. Please continue, or say 'start again' to restart. | ਹੁਣ ਤੱਕ {count} ਅੰਕ ਨੋਟ ਕੀਤੇ ਹਨ: {digits}। ਕਿਰਪਾ ਕਰਕੇ ਅੱਗੇ ਦੱਸੋ, ਜਾਂ ਦੁਬਾਰਾ ਸ਼ੁਰੂ ਕਰਨ ਲਈ 'ਦੁਬਾਰਾ' ਕਹੋ। |
| `wf_digits_readback_masked` | So far I have noted {count} digits, ending in {digits}. Please continue, or say 'start again' to restart. | ਹੁਣ ਤੱਕ {count} ਅੰਕ ਨੋਟ ਕੀਤੇ ਹਨ, ਆਖ਼ਰੀ ਅੰਕ {digits}। ਕਿਰਪਾ ਕਰਕੇ ਅੱਗੇ ਦੱਸੋ, ਜਾਂ ਦੁਬਾਰਾ ਸ਼ੁਰੂ ਕਰਨ ਲਈ 'ਦੁਬਾਰਾ' ਕਹੋ। |
| `wf_digits_overflow` | That has more digits than this number can have — let's start over. Please tell me the complete number once again. | ਇਸ ਨੰਬਰ ਵਿੱਚ ਜਿੰਨੇ ਅੰਕ ਹੋਣੇ ਚਾਹੀਦੇ ਹਨ, ਉਸ ਤੋਂ ਵੱਧ ਹੋ ਗਏ — ਦੁਬਾਰਾ ਸ਼ੁਰੂ ਕਰਦੇ ਹਾਂ। ਕਿਰਪਾ ਕਰਕੇ ਪੂਰਾ ਨੰਬਰ ਇੱਕ ਵਾਰ ਫਿਰ ਦੱਸੋ। |
| `wf_repeat` | Could you repeat that? | ਕਿਰਪਾ ਕਰਕੇ ਦੁਬਾਰਾ ਦੱਸੋਗੇ? |
| `wf_how_help` | How can I help you today? | ਦੱਸੋ, ਮੈਂ ਤੁਹਾਡੀ ਕੀ ਮਦਦ ਕਰਾਂ? |
| `wf_anything_else` | Is there anything else I can help you with? | ਹੋਰ ਕੋਈ ਮਦਦ ਚਾਹੀਦੀ ਹੈ? |
| `wf_kb_miss` | I couldn't find that in the information I have. | ਮਾਫ਼ ਕਰਨਾ, ਇਹ ਜਾਣਕਾਰੀ ਮੇਰੇ ਕੋਲ ਨਹੀਂ ਹੈ। |
| `wf_handover` | I'm having trouble capturing that. Let me connect you with an agent. | ਇਹ ਨੋਟ ਕਰਨ ਵਿੱਚ ਦਿੱਕਤ ਆ ਰਹੀ ਹੈ। ਤੁਹਾਨੂੰ ਸਾਡੇ ਏਜੰਟ ਨਾਲ ਜੋੜਿਆ ਜਾ ਰਿਹਾ ਹੈ। |
| `wf_error` | Something went wrong with this flow. Let me connect you with an agent. | ਕੁਝ ਗੜਬੜ ਹੋ ਗਈ ਹੈ। ਤੁਹਾਨੂੰ ਸਾਡੇ ਏਜੰਟ ਨਾਲ ਜੋੜਿਆ ਜਾ ਰਿਹਾ ਹੈ। |
| `wf_missing` | I'm sorry — I can't start that flow right now. Let me connect you with an agent. | ਮਾਫ਼ ਕਰਨਾ, ਇਹ ਇਸ ਵੇਲੇ ਸ਼ੁਰੂ ਨਹੀਂ ਹੋ ਸਕਦਾ। ਤੁਹਾਨੂੰ ਸਾਡੇ ਏਜੰਟ ਨਾਲ ਜੋੜਿਆ ਜਾ ਰਿਹਾ ਹੈ। |
| `wf_timeout` | I'm sorry, that took longer than expected. Let me connect you with an agent. | ਮਾਫ਼ ਕਰਨਾ, ਉਮੀਦ ਨਾਲੋਂ ਵੱਧ ਸਮਾਂ ਲੱਗ ਗਿਆ। ਤੁਹਾਨੂੰ ਸਾਡੇ ਏਜੰਟ ਨਾਲ ਜੋੜਿਆ ਜਾ ਰਿਹਾ ਹੈ। |
| `entry_retry_prefix` | Sorry, I couldn't understand that. | ਮਾਫ਼ ਕਰਨਾ, ਮੈਨੂੰ ਸਮਝ ਨਹੀਂ ਆਇਆ। |

## Kannada (`kn`)

### Words a caller says

| Meaning | Words |
| --- | --- |
| Yes (the whole reply means yes) | ಆಗಲಿ , ಆಯ್ತು , ಓಕೆ , ಖಂಡಿತ , ಸರಿ , ಹಾ , ಹಾಂ , ಹೂ , ಹೂಂ , ಹೌದು |
| No | ಅಲ್ಲ , ಇಲ್ಲ , ಇಲ್ಲಾ , ನೋ , ಬೇಡ |
| Agreement (ok, fine) | ಆಗಲಿ , ಆಯ್ತು , ಓಕೆ , ಸರಿ |
| Listening or attention words (hello, tell me, hmm) | ಆ , ಕೇಳಿ , ನಮಸ್ಕಾರ , ನಮಸ್ತೆ , ಹಲೋ , ಹೇಳಿ , ಹ್ಮ್ |
| Contact check (hello? listen) | ಕೇಳಿ , ಹಲೋ |
| Thanks | ಥ್ಯಾಂಕ್ಯೂ , ಥ್ಯಾಂಕ್ಸ್ , ಧನ್ಯವಾದ , ಧನ್ಯವಾದಗಳು |
| Goodbye | ಇಡ್ತೀನಿ , ಟಾಟಾ , ಬರ್ತೀನಿ , ಬಾಯ್ , ಬೈ |
| Address and courtesy (sir, madam, please) | ಅಕ್ಕ , ಅಣ್ಣ , ದಯವಿಟ್ಟು , ಪ್ಲೀಸ್ , ಮೇಡಂ , ಮೇಡಮ್ , ಸರ್ , ಸಾರ್ |
| Hello | ಹಲೋ , ಹೆಲೋ |
| Greeting at pickup | ನಮಸ್ಕಾರ , ನಮಸ್ತೆ |
| Words of "I can hear you / your voice is coming" | ಇದ್ದೀನಿ , ಇದ್ದೇನೆ , ಈಗ , ಕೇಳಿಸುತ್ತಿದೆ , ಕೇಳಿಸ್ತಿದೆ , ಕೇಳುತ್ತಿದೆ , ಕೇಳ್ತಿದೆ , ಚೆನ್ನಾಗಿ , ಧ್ವನಿ , ನನಗೆ , ನಿಮ್ಮ , ಲೈನ್‌ನಲ್ಲಿ |

### Lines the bot says

| Key | English | Draft |
| --- | --- | --- |
| `language_unsupported` | Sorry, I could not understand that language. I can help you in {languages}. Please continue in one of those. | ಕ್ಷಮಿಸಿ, ಆ ಭಾಷೆ ನನಗೆ ಅರ್ಥವಾಗಲಿಲ್ಲ. ನಾನು {languages} ನಲ್ಲಿ ನಿಮಗೆ ಸಹಾಯ ಮಾಡಬಲ್ಲೆ. ದಯವಿಟ್ಟು ಅವುಗಳಲ್ಲಿ ಒಂದು ಭಾಷೆಯಲ್ಲಿ ಮಾತನಾಡಿ. |
| `clarify` | Sorry, could you tell me a bit more about what you need? | ಕ್ಷಮಿಸಿ, ನಿಮಗೆ ಏನು ಬೇಕು ಅಂತ ಸ್ವಲ್ಪ ವಿವರವಾಗಿ ಹೇಳ್ತೀರಾ? |
| `safety` | For your security, please never share card numbers, OTPs or passwords on this call. How else can I help you? | ನಿಮ್ಮ ಸುರಕ್ಷತೆಗಾಗಿ, ಕಾರ್ಡ್ ನಂಬರ್, OTP ಅಥವಾ ಪಾಸ್‌ವರ್ಡ್ ಅನ್ನು ಈ ಕಾಲ್‌ನಲ್ಲಿ ಎಂದಿಗೂ ಹೇಳಬೇಡಿ. ಬೇರೆ ಏನಾದರೂ ಸಹಾಯ ಬೇಕಾ? |
| `error` | I'm sorry, something went wrong on my end. Could you say that again? | ಕ್ಷಮಿಸಿ, ನನ್ನ ಕಡೆಯಿಂದ ಏನೋ ತಪ್ಪಾಗಿದೆ. ದಯವಿಟ್ಟು ಮತ್ತೊಮ್ಮೆ ಹೇಳ್ತೀರಾ? |
| `kb_miss` | I couldn't find that in the information I have. Would you like me to connect you with a human agent? | ಕ್ಷಮಿಸಿ, ಆ ಮಾಹಿತಿ ನನ್ನ ಬಳಿ ಇಲ್ಲ. ನಿಮ್ಮನ್ನು ನಮ್ಮ ಏಜೆಂಟ್‌ಗೆ ಕನೆಕ್ಟ್ ಮಾಡಲಾ? |
| `handoff` | I understand — let me connect you with a human agent. Please hold on. | ಸರಿ, ನಿಮ್ಮನ್ನು ನಮ್ಮ ಏಜೆಂಟ್‌ಗೆ ಕನೆಕ್ಟ್ ಮಾಡುತ್ತಿದ್ದೇನೆ. ದಯವಿಟ್ಟು ಲೈನ್‌ನಲ್ಲೇ ಇರಿ. |
| `hangup_ack` | Alright, ending the call now. Goodbye! | ಸರಿ, ಕಾಲ್ ಮುಗಿಸುತ್ತಿದ್ದೇನೆ. ಧನ್ಯವಾದಗಳು. |
| `dnc_ack` | Understood — this number will be marked do-not-call and you won't be contacted again. Goodbye. | ಸರಿ — ಈ ನಂಬರ್ ಅನ್ನು ಡೂ-ನಾಟ್-ಕಾಲ್ ಪಟ್ಟಿಗೆ ಸೇರಿಸಲಾಗುತ್ತದೆ, ನಿಮಗೆ ಮತ್ತೆ ಕಾಲ್ ಬರುವುದಿಲ್ಲ. ಧನ್ಯವಾದಗಳು. |
| `silence_check_1` | Hello, can you hear me? | ಹಲೋ, ನನ್ನ ಧ್ವನಿ ಕೇಳಿಸ್ತಿದೆಯಾ? |
| `silence_check_2` | Hello, are you still there? | ಹಲೋ, ನೀವು ಲೈನ್‌ನಲ್ಲಿ ಇದ್ದೀರಾ? |
| `silence_check_3` | Are you still on the line? I am here whenever you are ready. | ನೀವು ಇನ್ನೂ ಲೈನ್‌ನಲ್ಲಿ ಇದ್ದೀರಾ? ನೀವು ಹೇಳಿ, ನಾನು ಇಲ್ಲೇ ಇದ್ದೇನೆ. |
| `silence_close` | It seems you are unable to talk right now. I will connect with you later. Goodbye! | ನಿಮಗೆ ಈಗ ಮಾತನಾಡಲು ಆಗುತ್ತಿಲ್ಲ ಅನ್ನಿಸುತ್ತಿದೆ. ನಾವು ನಿಮ್ಮನ್ನು ನಂತರ ಸಂಪರ್ಕಿಸುತ್ತೇವೆ. ಧನ್ಯವಾದಗಳು! |
| `hold_ack` | Sure, I am on the line. Take your time. | ಖಂಡಿತ, ನಾನು ಲೈನ್‌ನಲ್ಲೇ ಇದ್ದೇನೆ. |
| `hold_checkin` | I am still on the line. Please tell me when you are ready. | ನಾನು ಲೈನ್‌ನಲ್ಲೇ ಇದ್ದೇನೆ. ನೀವು ರೆಡಿ ಆದಾಗ ಹೇಳಿ. |
| `repeat_none` | I haven't said anything yet. | ನಾನು ಇನ್ನೂ ಏನೂ ಹೇಳಿಲ್ಲ. |
| `slower_ack` | Of course, I'll slow down. What would you like to know? | ಸರಿ, ನಿಧಾನವಾಗಿ ಹೇಳ್ತೀನಿ. ಹೇಳಿ, ನಿಮಗೆ ಏನು ತಿಳಿಯಬೇಕು? |
| `ack` | Alright. | ಸರಿ. |
| `wf_retry_prefix` | Sorry, I didn't catch that. | ಕ್ಷಮಿಸಿ, ನನಗೆ ಸರಿಯಾಗಿ ಕೇಳಿಸಲಿಲ್ಲ. |
| `wf_more_detail` | Could you tell me a bit more? | ಸ್ವಲ್ಪ ವಿವರವಾಗಿ ಹೇಳ್ತೀರಾ? |
| `wf_identifier_confirm` | I heard your {label} as {value}. Is that correct? Please say yes or no. | ನಿಮ್ಮ {label} {value} ಅಂತ ಕೇಳಿಸಿತು. ಇದು ಸರಿನಾ? ದಯವಿಟ್ಟು ಹೌದು ಅಥವಾ ಇಲ್ಲ ಅಂತ ಹೇಳಿ. |
| `wf_phone_recapture` | Please repeat your complete phone number slowly. | ದಯವಿಟ್ಟು ನಿಮ್ಮ ಪೂರ್ತಿ ಫೋನ್ ನಂಬರ್ ಅನ್ನು ನಿಧಾನವಾಗಿ ಮತ್ತೊಮ್ಮೆ ಹೇಳಿ. |
| `wf_identifier_recapture` | Please repeat your complete ID slowly, including any letters. | ದಯವಿಟ್ಟು ನಿಮ್ಮ ಪೂರ್ತಿ ID ಅನ್ನು, ಅಕ್ಷರಗಳ ಸಮೇತ, ನಿಧಾನವಾಗಿ ಮತ್ತೊಮ್ಮೆ ಹೇಳಿ. |
| `wf_digits_partial` | Okay, I have noted the digits so far — please continue. | ಸರಿ, ಇಲ್ಲಿಯವರೆಗಿನ ಅಂಕಿಗಳನ್ನು ನೋಟ್ ಮಾಡಿಕೊಂಡಿದ್ದೇನೆ — ಮುಂದುವರಿಸಿ. |
| `wf_digits_partial_count` | I have noted {count} digits so far — please continue. | ಇಲ್ಲಿಯವರೆಗೆ {count} ಅಂಕಿಗಳನ್ನು ನೋಟ್ ಮಾಡಿಕೊಂಡಿದ್ದೇನೆ — ಮುಂದುವರಿಸಿ. |
| `wf_digits_restart` | Okay, let's start over — please tell me the complete number again. | ಸರಿ, ಮತ್ತೆ ಮೊದಲಿನಿಂದ ಶುರು ಮಾಡೋಣ — ದಯವಿಟ್ಟು ಪೂರ್ತಿ ನಂಬರ್ ಮತ್ತೊಮ್ಮೆ ಹೇಳಿ. |
| `wf_digits_none` | I haven't noted any digits yet — please tell me the number. | ನಾನು ಇನ್ನೂ ಯಾವ ಅಂಕಿಯನ್ನೂ ನೋಟ್ ಮಾಡಿಕೊಂಡಿಲ್ಲ — ದಯವಿಟ್ಟು ನಂಬರ್ ಹೇಳಿ. |
| `wf_digits_readback` | So far I have noted {count} digits: {digits}. Please continue, or say 'start again' to restart. | ಇಲ್ಲಿಯವರೆಗೆ {count} ಅಂಕಿಗಳನ್ನು ನೋಟ್ ಮಾಡಿಕೊಂಡಿದ್ದೇನೆ: {digits}. ದಯವಿಟ್ಟು ಮುಂದುವರಿಸಿ, ಅಥವಾ ಮತ್ತೆ ಶುರು ಮಾಡಲು 'ಮತ್ತೆ' ಅಂತ ಹೇಳಿ. |
| `wf_digits_readback_masked` | So far I have noted {count} digits, ending in {digits}. Please continue, or say 'start again' to restart. | ಇಲ್ಲಿಯವರೆಗೆ {count} ಅಂಕಿಗಳನ್ನು ನೋಟ್ ಮಾಡಿಕೊಂಡಿದ್ದೇನೆ, ಕೊನೆಯ ಅಂಕಿಗಳು {digits}. ದಯವಿಟ್ಟು ಮುಂದುವರಿಸಿ, ಅಥವಾ ಮತ್ತೆ ಶುರು ಮಾಡಲು 'ಮತ್ತೆ' ಅಂತ ಹೇಳಿ. |
| `wf_digits_overflow` | That has more digits than this number can have — let's start over. Please tell me the complete number once again. | ಈ ನಂಬರ್‌ನಲ್ಲಿ ಇರಬೇಕಾದ್ದಕ್ಕಿಂತ ಹೆಚ್ಚು ಅಂಕಿಗಳು ಬಂದಿವೆ — ಮತ್ತೆ ಶುರು ಮಾಡೋಣ. ದಯವಿಟ್ಟು ಪೂರ್ತಿ ನಂಬರ್ ಇನ್ನೊಮ್ಮೆ ಹೇಳಿ. |
| `wf_repeat` | Could you repeat that? | ದಯವಿಟ್ಟು ಮತ್ತೊಮ್ಮೆ ಹೇಳ್ತೀರಾ? |
| `wf_how_help` | How can I help you today? | ಹೇಳಿ, ನಾನು ನಿಮಗೆ ಏನು ಸಹಾಯ ಮಾಡಲಿ? |
| `wf_anything_else` | Is there anything else I can help you with? | ಬೇರೆ ಏನಾದರೂ ಸಹಾಯ ಬೇಕಾ? |
| `wf_kb_miss` | I couldn't find that in the information I have. | ಕ್ಷಮಿಸಿ, ಆ ಮಾಹಿತಿ ನನ್ನ ಬಳಿ ಇಲ್ಲ. |
| `wf_handover` | I'm having trouble capturing that. Let me connect you with an agent. | ಇದನ್ನು ನೋಟ್ ಮಾಡಿಕೊಳ್ಳಲು ತೊಂದರೆ ಆಗುತ್ತಿದೆ. ನಿಮ್ಮನ್ನು ನಮ್ಮ ಏಜೆಂಟ್‌ಗೆ ಕನೆಕ್ಟ್ ಮಾಡುತ್ತಿದ್ದೇನೆ. |
| `wf_error` | Something went wrong with this flow. Let me connect you with an agent. | ಏನೋ ತಪ್ಪಾಗಿದೆ. ನಿಮ್ಮನ್ನು ನಮ್ಮ ಏಜೆಂಟ್‌ಗೆ ಕನೆಕ್ಟ್ ಮಾಡುತ್ತಿದ್ದೇನೆ. |
| `wf_missing` | I'm sorry — I can't start that flow right now. Let me connect you with an agent. | ಕ್ಷಮಿಸಿ, ಇದನ್ನು ಈಗ ಶುರು ಮಾಡಲು ಆಗುತ್ತಿಲ್ಲ. ನಿಮ್ಮನ್ನು ನಮ್ಮ ಏಜೆಂಟ್‌ಗೆ ಕನೆಕ್ಟ್ ಮಾಡುತ್ತಿದ್ದೇನೆ. |
| `wf_timeout` | I'm sorry, that took longer than expected. Let me connect you with an agent. | ಕ್ಷಮಿಸಿ, ಅಂದುಕೊಂಡಿದ್ದಕ್ಕಿಂತ ಹೆಚ್ಚು ಸಮಯ ಹಿಡಿಯಿತು. ನಿಮ್ಮನ್ನು ನಮ್ಮ ಏಜೆಂಟ್‌ಗೆ ಕನೆಕ್ಟ್ ಮಾಡುತ್ತಿದ್ದೇನೆ. |
| `entry_retry_prefix` | Sorry, I couldn't understand that. | ಕ್ಷಮಿಸಿ, ನನಗೆ ಅರ್ಥವಾಗಲಿಲ್ಲ. |

### Short listening sounds of the bot

| Use | Draft |
| --- | --- |
| thinking | ಹ್ಮ್... / ಸರಿ... / ನೋಡೋಣ... |
| acknowledgement | ಸರಿ... / ಅರ್ಥವಾಯಿತು... / ಹೌದು... |
| checking | ಒಂದು ಕ್ಷಣ, ಪರಿಶೀಲಿಸುತ್ತೇನೆ... / ಸರಿ, ಈಗಲೇ ನೋಡುತ್ತೇನೆ... |
| critical_checking | ಒಂದು ಕ್ಷಣ, ಪರಿಶೀಲಿಸುತ್ತೇನೆ. |
| empathy | ನಿಮ್ಮ ಪರಿಸ್ಥಿತಿ ಅರ್ಥವಾಯಿತು. / ಸರಿ, ಅರ್ಥವಾಯಿತು. |
| backchannel | ಹ್ಮ್... / ಸರಿ... / ಹೌದು... |
| correction_token | ಕ್ಷಮಿಸಿ |

## Bengali (`bn`)

### Words a caller says

| Meaning | Words |
| --- | --- |
| Yes (the whole reply means yes) | অবশ্যই , আচ্ছা , ওকে , জি , ঠিক , নিশ্চয়ই , হাঁ , হুম , হ্যা , হ্যাঁ |
| No | না , নাহ , নো |
| Agreement (ok, fine) | আচ্ছা , ওকে , ঠিক |
| Listening or attention words (hello, tell me, hmm) | নমস্কার , বলুন , বলো , শুনুন , হুঁ , হ্যালো |
| Contact check (hello? listen) | শুনছেন , শুনুন , হ্যালো |
| Thanks | থ্যাংকস , থ্যাঙ্কস , ধন্যবাদ |
| Goodbye | আসছি , টাটা , বাই , রাখছি |
| Address and courtesy (sir, madam, please) | দয়া , দাদা , দিদি , প্লিজ , ম্যাডাম , স্যার |
| "is" after a yes word (as in "ok it is") | আছে |
| Hello | হেলো , হ্যালো |
| Greeting at pickup | নমস্কার |
| Words of "I can hear you / your voice is coming" | আওয়াজ , আছি , আপনার , আমি , এখন , কথা , পরিষ্কার , পাচ্ছি , যাচ্ছে , লাইনে , শুনতে , শোনা |

### Lines the bot says

| Key | English | Draft |
| --- | --- | --- |
| `language_unsupported` | Sorry, I could not understand that language. I can help you in {languages}. Please continue in one of those. | দুঃখিত, ওই ভাষাটা আমি বুঝতে পারিনি। আমি {languages} ভাষায় আপনাকে সাহায্য করতে পারি। অনুগ্রহ করে তার মধ্যে একটা ভাষায় বলুন। |
| `clarify` | Sorry, could you tell me a bit more about what you need? | দুঃখিত, আপনার ঠিক কী দরকার, একটু বিস্তারিত বলবেন? |
| `safety` | For your security, please never share card numbers, OTPs or passwords on this call. How else can I help you? | আপনার নিরাপত্তার জন্য, কার্ড নম্বর, OTP বা পাসওয়ার্ড এই কলে কখনও বলবেন না। আর কোনও সাহায্য লাগবে? |
| `error` | I'm sorry, something went wrong on my end. Could you say that again? | দুঃখিত, আমার দিক থেকে একটা সমস্যা হয়েছে। অনুগ্রহ করে আর একবার বলবেন? |
| `kb_miss` | I couldn't find that in the information I have. Would you like me to connect you with a human agent? | দুঃখিত, এই তথ্যটা আমার কাছে নেই। আপনি কি আমাদের এজেন্টের সঙ্গে কথা বলতে চান? |
| `handoff` | I understand — let me connect you with a human agent. Please hold on. | ঠিক আছে, আপনাকে আমাদের এজেন্টের সঙ্গে যুক্ত করছি। অনুগ্রহ করে লাইনে থাকুন। |
| `hangup_ack` | Alright, ending the call now. Goodbye! | ঠিক আছে, কলটা শেষ করছি। ধন্যবাদ। |
| `dnc_ack` | Understood — this number will be marked do-not-call and you won't be contacted again. Goodbye. | ঠিক আছে — এই নম্বরটা ডু-নট-কল তালিকায় রাখা হবে এবং আপনাকে আর কল করা হবে না। ধন্যবাদ। |
| `silence_check_1` | Hello, can you hear me? | হ্যালো, আমার কথা শুনতে পাচ্ছেন? |
| `silence_check_2` | Hello, are you still there? | হ্যালো, আপনি লাইনে আছেন? |
| `silence_check_3` | Are you still on the line? I am here whenever you are ready. | আপনি কি এখনও লাইনে আছেন? আপনি বলুন, আমি এখানেই আছি। |
| `silence_close` | It seems you are unable to talk right now. I will connect with you later. Goodbye! | মনে হচ্ছে আপনি এখন কথা বলতে পারছেন না। আমরা পরে আপনার সঙ্গে যোগাযোগ করব। ধন্যবাদ! |
| `hold_ack` | Sure, I am on the line. Take your time. | অবশ্যই, আমি লাইনে আছি। |
| `hold_checkin` | I am still on the line. Please tell me when you are ready. | আমি লাইনেই আছি। আপনি তৈরি হলে বলবেন। |
| `repeat_none` | I haven't said anything yet. | আমি এখনও কিছু বলিনি। |
| `slower_ack` | Of course, I'll slow down. What would you like to know? | ঠিক আছে, এবার আস্তে বলছি। বলুন, আপনি কী জানতে চান? |
| `ack` | Alright. | ঠিক আছে। |
| `wf_retry_prefix` | Sorry, I didn't catch that. | দুঃখিত, আমি ঠিক শুনতে পাইনি। |
| `wf_more_detail` | Could you tell me a bit more? | একটু বিস্তারিত বলবেন? |
| `wf_identifier_confirm` | I heard your {label} as {value}. Is that correct? Please say yes or no. | আপনার {label} আমি {value} শুনেছি। এটা কি ঠিক? অনুগ্রহ করে হ্যাঁ বা না বলুন। |
| `wf_phone_recapture` | Please repeat your complete phone number slowly. | অনুগ্রহ করে আপনার পুরো ফোন নম্বরটা ধীরে ধীরে আবার বলুন। |
| `wf_identifier_recapture` | Please repeat your complete ID slowly, including any letters. | অনুগ্রহ করে আপনার পুরো ID, অক্ষর সহ, ধীরে ধীরে আবার বলুন। |
| `wf_digits_partial` | Okay, I have noted the digits so far — please continue. | ঠিক আছে, এখন পর্যন্ত বলা সংখ্যাগুলো নোট করেছি — বলতে থাকুন। |
| `wf_digits_partial_count` | I have noted {count} digits so far — please continue. | এখন পর্যন্ত {count}টা সংখ্যা নোট করেছি — বলতে থাকুন। |
| `wf_digits_restart` | Okay, let's start over — please tell me the complete number again. | ঠিক আছে, আবার প্রথম থেকে শুরু করি — অনুগ্রহ করে পুরো নম্বরটা আবার বলুন। |
| `wf_digits_none` | I haven't noted any digits yet — please tell me the number. | আমি এখনও কোনও সংখ্যা নোট করিনি — অনুগ্রহ করে নম্বরটা বলুন। |
| `wf_digits_readback` | So far I have noted {count} digits: {digits}. Please continue, or say 'start again' to restart. | এখন পর্যন্ত {count}টা সংখ্যা নোট করেছি: {digits}। অনুগ্রহ করে বলতে থাকুন, অথবা আবার শুরু করতে 'আবার' বলুন। |
| `wf_digits_readback_masked` | So far I have noted {count} digits, ending in {digits}. Please continue, or say 'start again' to restart. | এখন পর্যন্ত {count}টা সংখ্যা নোট করেছি, শেষ সংখ্যাগুলো {digits}। অনুগ্রহ করে বলতে থাকুন, অথবা আবার শুরু করতে 'আবার' বলুন। |
| `wf_digits_overflow` | That has more digits than this number can have — let's start over. Please tell me the complete number once again. | এই নম্বরে যতগুলো সংখ্যা থাকার কথা, তার চেয়ে বেশি হয়ে গেছে — আবার শুরু করি। অনুগ্রহ করে পুরো নম্বরটা আর একবার বলুন। |
| `wf_repeat` | Could you repeat that? | অনুগ্রহ করে আর একবার বলবেন? |
| `wf_how_help` | How can I help you today? | বলুন, আমি আপনাকে কীভাবে সাহায্য করতে পারি? |
| `wf_anything_else` | Is there anything else I can help you with? | আর কোনও সাহায্য লাগবে? |
| `wf_kb_miss` | I couldn't find that in the information I have. | দুঃখিত, এই তথ্যটা আমার কাছে নেই। |
| `wf_handover` | I'm having trouble capturing that. Let me connect you with an agent. | এটা নোট করতে অসুবিধা হচ্ছে। আপনাকে আমাদের এজেন্টের সঙ্গে যুক্ত করছি। |
| `wf_error` | Something went wrong with this flow. Let me connect you with an agent. | একটা সমস্যা হয়েছে। আপনাকে আমাদের এজেন্টের সঙ্গে যুক্ত করছি। |
| `wf_missing` | I'm sorry — I can't start that flow right now. Let me connect you with an agent. | দুঃখিত, এটা এখন শুরু করা যাচ্ছে না। আপনাকে আমাদের এজেন্টের সঙ্গে যুক্ত করছি। |
| `wf_timeout` | I'm sorry, that took longer than expected. Let me connect you with an agent. | দুঃখিত, যতটা ভাবা হয়েছিল তার চেয়ে বেশি সময় লাগল। আপনাকে আমাদের এজেন্টের সঙ্গে যুক্ত করছি। |
| `entry_retry_prefix` | Sorry, I couldn't understand that. | দুঃখিত, আমি বুঝতে পারিনি। |

### Short listening sounds of the bot

| Use | Draft |
| --- | --- |
| thinking | হুম... / আচ্ছা... / দেখছি... |
| acknowledgement | ঠিক আছে... / বুঝেছি... / হ্যাঁ... |
| checking | এক মুহূর্ত, দেখে নিচ্ছি... / আচ্ছা, এখনই দেখছি... |
| critical_checking | এক মুহূর্ত, যাচাই করে নিচ্ছি। |
| empathy | আপনার কথাটা বুঝতে পারছি। / আচ্ছা, বুঝেছি। |
| backchannel | হুম... / আচ্ছা... / হ্যাঁ... |
| correction_token | দুঃখিত |

## Urdu (`ur`)

### Words a caller says

| Meaning | Words |
| --- | --- |
| Yes (the whole reply means yes) | اوکے , بالکل , جی , صحیح , ضرور , ٹھیک , ہاں |
| No | نہ , نہیں |
| Agreement (ok, fine) | اوکے , صحیح , ٹھیک |
| Listening or attention words (hello, tell me, hmm) | آداب , بتائیے , بولیے , سنیں , سنیے , ہیلو |
| Contact check (hello? listen) | سنیں , سنیے , ہیلو |
| Thanks | تھینکس , شکریہ , مہربانی |
| Goodbye | بائے |
| Address and courtesy (sir, madam, please) | جناب , سر , صاحب , میڈم , پلیز |
| "is" after a yes word (as in "ok it is") | ہیں , ہے |
| Polite particle | جی |
| Returned greeting or farewell | اچھا |
| Hello | ہلو , ہیلو |
| Greeting at pickup | آداب , السلام , سلام , علیکم |
| Words of "I can hear you / your voice is coming" | آ , آواز , آپ , اب , ابھی , بالکل , دے , رہا , رہی , رہے , سن , سنائی , صاف , لائن , مجھے , پر , کی , ہوں |

### Lines the bot says

| Key | English | Draft |
| --- | --- | --- |
| `language_unsupported` | Sorry, I could not understand that language. I can help you in {languages}. Please continue in one of those. | معاف کیجیے، وہ زبان مجھے سمجھ نہیں آئی۔ {languages} میں آپ کی مدد ہو سکتی ہے۔ براہِ کرم ان میں سے کسی ایک زبان میں بات کیجیے۔ |
| `clarify` | Sorry, could you tell me a bit more about what you need? | معاف کیجیے، ذرا تفصیل سے بتائیے کہ آپ کو کیا چاہیے؟ |
| `safety` | For your security, please never share card numbers, OTPs or passwords on this call. How else can I help you? | آپ کی حفاظت کے لیے، کارڈ نمبر، OTP یا پاس ورڈ اس کال پر کبھی نہ بتائیں۔ بتائیے، اور کیا مدد چاہیے؟ |
| `error` | I'm sorry, something went wrong on my end. Could you say that again? | معاف کیجیے، کچھ گڑبڑ ہو گئی۔ براہِ کرم دوبارہ بتائیے۔ |
| `kb_miss` | I couldn't find that in the information I have. Would you like me to connect you with a human agent? | معاف کیجیے، یہ معلومات میرے پاس نہیں ہے۔ کیا آپ ہمارے ایجنٹ سے بات کرنا چاہیں گے؟ |
| `handoff` | I understand — let me connect you with a human agent. Please hold on. | ٹھیک ہے، آپ کو ہمارے ایجنٹ سے ملایا جا رہا ہے۔ براہِ کرم لائن پر رہیے۔ |
| `hangup_ack` | Alright, ending the call now. Goodbye! | ٹھیک ہے، کال بند کی جا رہی ہے۔ شکریہ۔ |
| `dnc_ack` | Understood — this number will be marked do-not-call and you won't be contacted again. Goodbye. | ٹھیک ہے — یہ نمبر ڈو ناٹ کال فہرست میں ڈال دیا جائے گا اور آپ کو دوبارہ کال نہیں کی جائے گی۔ شکریہ۔ |
| `silence_check_1` | Hello, can you hear me? | ہیلو، کیا میری آواز آ رہی ہے؟ |
| `silence_check_2` | Hello, are you still there? | ہیلو، کیا آپ لائن پر ہیں؟ |
| `silence_check_3` | Are you still on the line? I am here whenever you are ready. | کیا آپ ابھی لائن پر ہیں؟ آپ بولیے، میں یہیں ہوں۔ |
| `silence_close` | It seems you are unable to talk right now. I will connect with you later. Goodbye! | لگتا ہے آپ ابھی بات نہیں کر پا رہے۔ آپ سے بعد میں رابطہ کیا جائے گا۔ شکریہ! |
| `hold_ack` | Sure, I am on the line. Take your time. | جی بالکل، میں لائن پر ہوں۔ |
| `hold_checkin` | I am still on the line. Please tell me when you are ready. | جی، میں لائن پر ہی ہوں۔ جب آپ تیار ہوں تو بتائیے۔ |
| `repeat_none` | I haven't said anything yet. | ابھی تک میں نے کچھ نہیں کہا۔ |
| `slower_ack` | Of course, I'll slow down. What would you like to know? | ٹھیک ہے، اب آہستہ بتاتے ہیں۔ بتائیے، آپ کیا جاننا چاہتے ہیں؟ |
| `ack` | Alright. | ٹھیک ہے۔ |
| `wf_retry_prefix` | Sorry, I didn't catch that. | معاف کیجیے، ٹھیک سے سنائی نہیں دیا۔ |
| `wf_more_detail` | Could you tell me a bit more? | ذرا تفصیل سے بتائیے؟ |
| `wf_identifier_confirm` | I heard your {label} as {value}. Is that correct? Please say yes or no. | میں نے آپ کا {label} {value} سنا ہے۔ کیا یہ درست ہے؟ براہِ کرم ہاں یا نہیں میں بتائیے۔ |
| `wf_phone_recapture` | Please repeat your complete phone number slowly. | براہِ کرم اپنا پورا فون نمبر آہستہ آہستہ دوبارہ بتائیے۔ |
| `wf_identifier_recapture` | Please repeat your complete ID slowly, including any letters. | براہِ کرم اپنا پورا ID، حروف سمیت، آہستہ آہستہ دوبارہ بتائیے۔ |
| `wf_digits_partial` | Okay, I have noted the digits so far — please continue. | ٹھیک ہے، اب تک کے ہندسے نوٹ کر لیے ہیں — آگے بتائیے۔ |
| `wf_digits_partial_count` | I have noted {count} digits so far — please continue. | اب تک {count} ہندسے نوٹ کیے ہیں — آگے بتائیے۔ |
| `wf_digits_restart` | Okay, let's start over — please tell me the complete number again. | ٹھیک ہے، دوبارہ شروع کرتے ہیں — براہِ کرم پورا نمبر پھر سے بتائیے۔ |
| `wf_digits_none` | I haven't noted any digits yet — please tell me the number. | ابھی تک کوئی ہندسہ نوٹ نہیں ہوا — براہِ کرم نمبر بتائیے۔ |
| `wf_digits_readback` | So far I have noted {count} digits: {digits}. Please continue, or say 'start again' to restart. | اب تک {count} ہندسے نوٹ کیے ہیں: {digits}۔ براہِ کرم آگے بتائیے، یا دوبارہ شروع کرنے کے لیے 'پھر سے' کہیے۔ |
| `wf_digits_readback_masked` | So far I have noted {count} digits, ending in {digits}. Please continue, or say 'start again' to restart. | اب تک {count} ہندسے نوٹ کیے ہیں، آخری ہندسے {digits}۔ براہِ کرم آگے بتائیے، یا دوبارہ شروع کرنے کے لیے 'پھر سے' کہیے۔ |
| `wf_digits_overflow` | That has more digits than this number can have — let's start over. Please tell me the complete number once again. | اس نمبر میں جتنے ہندسے ہونے چاہییں، اس سے زیادہ ہو گئے — دوبارہ شروع کرتے ہیں۔ براہِ کرم پورا نمبر ایک بار پھر بتائیے۔ |
| `wf_repeat` | Could you repeat that? | براہِ کرم دوبارہ بتائیے؟ |
| `wf_how_help` | How can I help you today? | بتائیے، میں آپ کی کیا مدد کروں؟ |
| `wf_anything_else` | Is there anything else I can help you with? | کیا اور کوئی مدد چاہیے؟ |
| `wf_kb_miss` | I couldn't find that in the information I have. | معاف کیجیے، یہ معلومات میرے پاس نہیں ہے۔ |
| `wf_handover` | I'm having trouble capturing that. Let me connect you with an agent. | یہ نوٹ کرنے میں دشواری ہو رہی ہے۔ آپ کو ہمارے ایجنٹ سے ملایا جا رہا ہے۔ |
| `wf_error` | Something went wrong with this flow. Let me connect you with an agent. | کچھ گڑبڑ ہو گئی ہے۔ آپ کو ہمارے ایجنٹ سے ملایا جا رہا ہے۔ |
| `wf_missing` | I'm sorry — I can't start that flow right now. Let me connect you with an agent. | معاف کیجیے، یہ ابھی شروع نہیں ہو پا رہا۔ آپ کو ہمارے ایجنٹ سے ملایا جا رہا ہے۔ |
| `wf_timeout` | I'm sorry, that took longer than expected. Let me connect you with an agent. | معاف کیجیے، توقع سے زیادہ وقت لگ گیا۔ آپ کو ہمارے ایجنٹ سے ملایا جا رہا ہے۔ |
| `entry_retry_prefix` | Sorry, I couldn't understand that. | معاف کیجیے، مجھے سمجھ نہیں آیا۔ |

## Odia (`or`)

### Words a caller says

| Meaning | Words |
| --- | --- |
| Yes (the whole reply means yes) | ଆଚ୍ଛା , ଓକେ , ଠିକ , ଠିକ୍ , ହଁ , ହଉ |
| No | ନା , ନାଇଁ , ନାହିଁ |
| Agreement (ok, fine) | ଓକେ , ଠିକ , ଠିକ୍ , ହଉ |
| Listening or attention words (hello, tell me, hmm) | କୁହନ୍ତୁ , ନମସ୍କାର , ଶୁଣନ୍ତୁ , ହେଲୋ |
| Contact check (hello? listen) | ଶୁଣନ୍ତୁ , ହେଲୋ |
| Thanks | ଧନ୍ୟବାଦ |
| Goodbye | ବାଏ , ରଖୁଛି |
| Address and courtesy (sir, madam, please) | ମ୍ୟାଡାମ୍ , ସାର୍ |
| "is" after a yes word (as in "ok it is") | ଅଛି |
| Hello | ହାଲୋ , ହେଲୋ |
| Greeting at pickup | ନମସ୍କାର |
| Words of "I can hear you / your voice is coming" | ଆପଣଙ୍କ , ଏବେ , କଥା , ମୋତେ , ଲାଇନ୍‌ରେ , ଶୁଣାଯାଉଛି , ଶୁଭୁଛି |

### Lines the bot says

| Key | English | Draft |
| --- | --- | --- |
| `language_unsupported` | Sorry, I could not understand that language. I can help you in {languages}. Please continue in one of those. | କ୍ଷମା କରନ୍ତୁ, ସେ ଭାଷା ମୁଁ ବୁଝିପାରିଲି ନାହିଁ। ମୁଁ {languages} ରେ ଆପଣଙ୍କୁ ସାହାଯ୍ୟ କରିପାରିବି। ଦୟାକରି ସେଥିରୁ ଗୋଟିଏ ଭାଷାରେ କୁହନ୍ତୁ। |
| `clarify` | Sorry, could you tell me a bit more about what you need? | କ୍ଷମା କରନ୍ତୁ, ଆପଣଙ୍କର କ'ଣ ଦରକାର, ଟିକେ ବିସ୍ତାରରେ କହିବେ କି? |
| `safety` | For your security, please never share card numbers, OTPs or passwords on this call. How else can I help you? | ଆପଣଙ୍କ ସୁରକ୍ଷା ପାଇଁ, କାର୍ଡ ନମ୍ବର, OTP କିମ୍ବା ପାସୱାର୍ଡ ଏହି କଲ୍‌ରେ କେବେ କୁହନ୍ତୁ ନାହିଁ। ଆଉ କିଛି ସାହାଯ୍ୟ ଦରକାର କି? |
| `error` | I'm sorry, something went wrong on my end. Could you say that again? | କ୍ଷମା କରନ୍ତୁ, ମୋ ପଟୁ କିଛି ଭୁଲ ହୋଇଗଲା। ଦୟାକରି ଆଉ ଥରେ କହିବେ କି? |
| `kb_miss` | I couldn't find that in the information I have. Would you like me to connect you with a human agent? | କ୍ଷମା କରନ୍ତୁ, ଏହି ସୂଚନା ମୋ ପାଖରେ ନାହିଁ। ଆପଣ ଆମ ଏଜେଣ୍ଟଙ୍କ ସହ କଥା ହେବାକୁ ଚାହାଁନ୍ତି କି? |
| `handoff` | I understand — let me connect you with a human agent. Please hold on. | ଠିକ୍ ଅଛି, ଆପଣଙ୍କୁ ଆମ ଏଜେଣ୍ଟଙ୍କ ସହ ଯୋଡୁଛି। ଦୟାକରି ଲାଇନ୍‌ରେ ରୁହନ୍ତୁ। |
| `hangup_ack` | Alright, ending the call now. Goodbye! | ଠିକ୍ ଅଛି, କଲ୍ ବନ୍ଦ କରୁଛି। ଧନ୍ୟବାଦ। |
| `dnc_ack` | Understood — this number will be marked do-not-call and you won't be contacted again. Goodbye. | ଠିକ୍ ଅଛି — ଏହି ନମ୍ବରକୁ ଡୁ-ନଟ୍-କଲ୍ ତାଲିକାରେ ରଖାଯିବ ଏବଂ ଆପଣଙ୍କୁ ଆଉ କଲ୍ କରାଯିବ ନାହିଁ। ଧନ୍ୟବାଦ। |
| `silence_check_1` | Hello, can you hear me? | ହେଲୋ, ମୋ କଥା ଶୁଣାଯାଉଛି କି? |
| `silence_check_2` | Hello, are you still there? | ହେଲୋ, ଆପଣ ଲାଇନ୍‌ରେ ଅଛନ୍ତି କି? |
| `silence_check_3` | Are you still on the line? I am here whenever you are ready. | ଆପଣ ଏବେ ବି ଲାଇନ୍‌ରେ ଅଛନ୍ତି କି? ଆପଣ କୁହନ୍ତୁ, ମୁଁ ଏଇଠି ଅଛି। |
| `silence_close` | It seems you are unable to talk right now. I will connect with you later. Goodbye! | ଲାଗୁଛି ଆପଣ ଏବେ କଥା ହୋଇପାରୁ ନାହାଁନ୍ତି। ଆମେ ଆପଣଙ୍କ ସହ ପରେ ଯୋଗାଯୋଗ କରିବୁ। ଧନ୍ୟବାଦ! |
| `hold_ack` | Sure, I am on the line. Take your time. | ନିଶ୍ଚୟ, ମୁଁ ଲାଇନ୍‌ରେ ଅଛି। |
| `hold_checkin` | I am still on the line. Please tell me when you are ready. | ମୁଁ ଲାଇନ୍‌ରେ ହିଁ ଅଛି। ଆପଣ ପ୍ରସ୍ତୁତ ହେଲେ କହିବେ। |
| `repeat_none` | I haven't said anything yet. | ମୁଁ ଏଯାଏଁ କିଛି କହିନାହିଁ। |
| `slower_ack` | Of course, I'll slow down. What would you like to know? | ଠିକ୍ ଅଛି, ଏବେ ଧୀରେ କହୁଛି। କୁହନ୍ତୁ, ଆପଣ କ'ଣ ଜାଣିବାକୁ ଚାହାଁନ୍ତି? |
| `ack` | Alright. | ଠିକ୍ ଅଛି। |
| `wf_retry_prefix` | Sorry, I didn't catch that. | କ୍ଷମା କରନ୍ତୁ, ମୁଁ ଠିକ୍ ଭାବେ ଶୁଣିପାରିଲି ନାହିଁ। |
| `wf_more_detail` | Could you tell me a bit more? | ଟିକେ ବିସ୍ତାରରେ କହିବେ କି? |
| `wf_identifier_confirm` | I heard your {label} as {value}. Is that correct? Please say yes or no. | ଆପଣଙ୍କ {label} ମୁଁ {value} ଶୁଣିଲି। ଏହା ଠିକ୍ କି? ଦୟାକରି ହଁ କିମ୍ବା ନା କୁହନ୍ତୁ। |
| `wf_phone_recapture` | Please repeat your complete phone number slowly. | ଦୟାକରି ଆପଣଙ୍କ ପୂରା ଫୋନ୍ ନମ୍ବର ଧୀରେ ଧୀରେ ଆଉ ଥରେ କୁହନ୍ତୁ। |
| `wf_identifier_recapture` | Please repeat your complete ID slowly, including any letters. | ଦୟାକରି ଆପଣଙ୍କ ପୂରା ID, ଅକ୍ଷର ସହିତ, ଧୀରେ ଧୀରେ ଆଉ ଥରେ କୁହନ୍ତୁ। |
| `wf_digits_partial` | Okay, I have noted the digits so far — please continue. | ଠିକ୍ ଅଛି, ଏଯାଏଁ କହିଥିବା ଅଙ୍କ ନୋଟ୍ କରିଛି — ଆଗକୁ କୁହନ୍ତୁ। |
| `wf_digits_partial_count` | I have noted {count} digits so far — please continue. | ଏଯାଏଁ {count}ଟି ଅଙ୍କ ନୋଟ୍ କରିଛି — ଆଗକୁ କୁହନ୍ତୁ। |
| `wf_digits_restart` | Okay, let's start over — please tell me the complete number again. | ଠିକ୍ ଅଛି, ପୁଣି ଆରମ୍ଭ କରିବା — ଦୟାକରି ପୂରା ନମ୍ବର ଆଉ ଥରେ କୁହନ୍ତୁ। |
| `wf_digits_none` | I haven't noted any digits yet — please tell me the number. | ମୁଁ ଏଯାଏଁ କୌଣସି ଅଙ୍କ ନୋଟ୍ କରିନାହିଁ — ଦୟାକରି ନମ୍ବର କୁହନ୍ତୁ। |
| `wf_digits_readback` | So far I have noted {count} digits: {digits}. Please continue, or say 'start again' to restart. | ଏଯାଏଁ {count}ଟି ଅଙ୍କ ନୋଟ୍ କରିଛି: {digits}। ଦୟାକରି ଆଗକୁ କୁହନ୍ତୁ, କିମ୍ବା ପୁଣି ଆରମ୍ଭ କରିବାକୁ 'ପୁଣି' କୁହନ୍ତୁ। |
| `wf_digits_readback_masked` | So far I have noted {count} digits, ending in {digits}. Please continue, or say 'start again' to restart. | ଏଯାଏଁ {count}ଟି ଅଙ୍କ ନୋଟ୍ କରିଛି, ଶେଷ ଅଙ୍କ {digits}। ଦୟାକରି ଆଗକୁ କୁହନ୍ତୁ, କିମ୍ବା ପୁଣି ଆରମ୍ଭ କରିବାକୁ 'ପୁଣି' କୁହନ୍ତୁ। |
| `wf_digits_overflow` | That has more digits than this number can have — let's start over. Please tell me the complete number once again. | ଏହି ନମ୍ବରରେ ଯେତିକି ଅଙ୍କ ରହିବା କଥା, ତା'ଠାରୁ ଅଧିକ ହୋଇଗଲା — ପୁଣି ଆରମ୍ଭ କରିବା। ଦୟାକରି ପୂରା ନମ୍ବର ଆଉ ଥରେ କୁହନ୍ତୁ। |
| `wf_repeat` | Could you repeat that? | ଦୟାକରି ଆଉ ଥରେ କହିବେ କି? |
| `wf_how_help` | How can I help you today? | କୁହନ୍ତୁ, ମୁଁ ଆପଣଙ୍କୁ କେମିତି ସାହାଯ୍ୟ କରିପାରିବି? |
| `wf_anything_else` | Is there anything else I can help you with? | ଆଉ କିଛି ସାହାଯ୍ୟ ଦରକାର କି? |
| `wf_kb_miss` | I couldn't find that in the information I have. | କ୍ଷମା କରନ୍ତୁ, ଏହି ସୂଚନା ମୋ ପାଖରେ ନାହିଁ। |
| `wf_handover` | I'm having trouble capturing that. Let me connect you with an agent. | ଏହା ନୋଟ୍ କରିବାରେ ଅସୁବିଧା ହେଉଛି। ଆପଣଙ୍କୁ ଆମ ଏଜେଣ୍ଟଙ୍କ ସହ ଯୋଡୁଛି। |
| `wf_error` | Something went wrong with this flow. Let me connect you with an agent. | କିଛି ଭୁଲ ହୋଇଯାଇଛି। ଆପଣଙ୍କୁ ଆମ ଏଜେଣ୍ଟଙ୍କ ସହ ଯୋଡୁଛି। |
| `wf_missing` | I'm sorry — I can't start that flow right now. Let me connect you with an agent. | କ୍ଷମା କରନ୍ତୁ, ଏହା ଏବେ ଆରମ୍ଭ ହୋଇପାରୁନାହିଁ। ଆପଣଙ୍କୁ ଆମ ଏଜେଣ୍ଟଙ୍କ ସହ ଯୋଡୁଛି। |
| `wf_timeout` | I'm sorry, that took longer than expected. Let me connect you with an agent. | କ୍ଷମା କରନ୍ତୁ, ଭାବିଥିବାଠାରୁ ଅଧିକ ସମୟ ଲାଗିଗଲା। ଆପଣଙ୍କୁ ଆମ ଏଜେଣ୍ଟଙ୍କ ସହ ଯୋଡୁଛି। |
| `entry_retry_prefix` | Sorry, I couldn't understand that. | କ୍ଷମା କରନ୍ତୁ, ମୁଁ ବୁଝିପାରିଲି ନାହିଁ। |

### Short listening sounds of the bot

| Use | Draft |
| --- | --- |
| thinking | ହୁଁ... / ଠିକ୍ ଅଛି... / ଦେଖୁଛି... |
| acknowledgement | ଠିକ୍ ଅଛି... / ବୁଝିଲି... / ହଁ... |
| checking | ଟିକେ ରୁହନ୍ତୁ, ଦେଖୁଛି... / ଠିକ୍ ଅଛି, ଏବେ ଦେଖୁଛି... |
| critical_checking | ଟିକେ ରୁହନ୍ତୁ, ଯାଞ୍ଚ କରୁଛି। |
| empathy | ଆପଣଙ୍କ କଥା ବୁଝିପାରୁଛି। / ଠିକ୍ ଅଛି, ବୁଝିଲି। |
| backchannel | ହୁଁ... / ଠିକ୍ ଅଛି... / ହଁ... |
| correction_token | କ୍ଷମା କରନ୍ତୁ |

## Malayalam (`ml`)

### Words a caller says (additions to the existing list)

| Meaning | Words |
| --- | --- |
| Yes (the whole reply means yes) | അതെ , അതേ , ആ , ആയിക്കോട്ടെ , ഉവ്വ് , ഓകെ , ഓക്കേ , ശരി , ശരിയാ , ശെരി , ഹാ |
| No | അല്ല , ഇല്ല , വേണ്ട |
| Agreement (ok, fine) | ഓകെ , ഓക്കേ , ശരി , ശെരി |
| Listening or attention words (hello, tell me, hmm) | ഉം , കേൾക്കു , കേൾക്കൂ , നമസ്കാരം , പറ , പറഞ്ഞോളൂ , പറയൂ , ഹം , ഹലോ |
| Contact check (hello? listen) | കേൾക്കു , കേൾക്കൂ , ഹലോ |
| Thanks | താങ്ക്യൂ , താങ്ക്സ് , നന്ദി |
| Goodbye | ടാറ്റാ , ബൈ , വെക്കട്ടെ , വെക്കുവാ |
| Address and courtesy (sir, madam, please) | ചേച്ചി , ചേട്ടാ , ദയവായി , പ്ലീസ് , മാഡം , സാർ , സർ |
| Hello | ഹലോ , ഹെലോ |
| Greeting at pickup | നമസ്കാരം , നമസ്തേ |
| Words of "I can hear you / your voice is coming" | ഇപ്പോൾ , എനിക്ക് , കേൾക്കാം , കേൾക്കുന്നു , കേൾക്കുന്നുണ്ട് , നിങ്ങളുടെ , ലൈനിൽ , ശബ്ദം |

## Tamil (`ta`)

### Words a caller says (additions to the existing list)

| Meaning | Words |
| --- | --- |
| Yes (the whole reply means yes) | ஆமா , ஆமாங்க , ஆமாம் , ஆம் , ஓகே , கண்டிப்பா , சரி , சரிங்க |
| No | இல்ல , இல்லங்க , இல்லை , இல்லைங்க , வேணாம் , வேண்டாம் |
| Agreement (ok, fine) | ஓகே , சரி , சரிங்க |
| Listening or attention words (hello, tell me, hmm) | ஆஹா , கேளுங்க , சொல்லு , சொல்லுங்க , சொல்லுங்கள் , ம் , ம்ம் , வணக்கம் , ஹலோ |
| Contact check (hello? listen) | கேளுங்க , ஹலோ |
| Thanks | தேங்க்யூ , தேங்க்ஸ் , நன்றி |
| Goodbye | டாட்டா , பை , வரேன் , வைக்கிறேன் |
| Address and courtesy (sir, madam, please) | அக்கா , அண்ணா , சார் , தயவுசெய்து , ப்ளீஸ் , மேடம் |
| Hello | ஹலோ , ஹெலோ |
| Greeting at pickup | வணக்கம் |
| Words of "I can hear you / your voice is coming" | இப்போ , இருக்கேன் , உங்க , உங்கள் , எனக்கு , குரல் , கேக்குது , கேட்கிறது , கேட்குது , நல்லா , லைன்ல |


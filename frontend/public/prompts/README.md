# Prompt recordings

Record one MP3 per line and save it as `public/prompts/{mr,hi,en}/{file}.mp3`.
Until a file exists, the phone's own voice reads the text; if it has no suitable
voice, the card stays on screen long enough to be read.

`recorded_centrally` is played only after the server answers `COMMITTED`.

| File | Marathi (mr) | Hindi (hi) | English (en) |
|---|---|---|---|
| `tap_to_speak.mp3` | बटण दाबा आणि बोला. | बटन दबाइए और बोलिए। | Tap the button and speak. |
| `not_heard.mp3` | आवाज ऐकू आली नाही. पुन्हा बोला. | आवाज़ सुनाई नहीं दी। फिर से बोलिए। | I could not hear you. Please speak again. |
| `microphone_off.mp3` | माइक बंद आहे. कीपॅड वापरा. | माइक बंद है। कीपैड इस्तेमाल कीजिए। | The microphone is off. Please use the keypad. |
| `is_this_right.mp3` | हे बरोबर आहे का? | क्या यह सही है? | Is this right? |
| `what_next.mp3` | पुढे काय करायचे? | आगे क्या करना है? | What next? |
| `saved_on_phone.mp3` | फोनमध्ये जतन केले आहे. नेटवर्क आल्यावर पाठवू. | फ़ोन में सेव है। नेटवर्क आने पर भेजेंगे। | Saved on this phone. It will be sent when there is a network. |
| `recorded_centrally.mp3` | झाले. कार्यालयात नोंद झाली आहे. | हो गया। दफ़्तर में दर्ज है। | Done. This is recorded at the office. |
| `needs_attention.mp3` | याकडे लक्ष द्यावे लागेल. कार्ड बघा. | इस पर ध्यान देना होगा। कार्ड देखिए। | This needs attention. Please look at the card. |
| `unsynced_before_sign_out.mp3` | काही नोंदी अजून पाठवलेल्या नाहीत. आधी नेटवर्क मिळू द्या. | कुछ एंट्री अभी भेजी नहीं गई हैं। पहले नेटवर्क आने दीजिए। | Some entries have not been sent yet. Please wait for a network first. |
| `camera_show_edges.mp3` | पूर्ण कागद दिसू द्या. | पूरा कागज़ दिखाइए। | Show the whole page. |
| `camera_more_light.mp3` | जास्त उजेडात या. | ज़्यादा रोशनी में आइए। | Move to brighter light. |
| `camera_less_glare.mp3` | कागदावर चमक येते आहे. फोन थोडा तिरका करा. | कागज़ पर चमक आ रही है। फ़ोन थोड़ा तिरछा कीजिए। | There is glare on the page. Tilt the phone a little. |
| `camera_hold_still.mp3` | फोन स्थिर धरा. | फ़ोन स्थिर रखिए। | Hold the phone still. |

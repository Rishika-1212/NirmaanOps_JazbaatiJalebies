import type { Locale } from '@/lib/api/types';

const S = {
  speak: { mr: 'बोला', hi: 'बोलिए', en: 'Speak' },
  tapToSpeak: { mr: 'बटण दाबा आणि बोला', hi: 'बटन दबाइए और बोलिए', en: 'Tap the button and speak' },
  listening: { mr: 'ऐकत आहे…', hi: 'सुन रहे हैं…', en: 'Listening…' },
  stop: { mr: 'थांबवा', hi: 'रोकिए', en: 'Stop' },
  working: { mr: 'समजून घेत आहे…', hi: 'समझ रहे हैं…', en: 'Working it out…' },
  playing: { mr: 'ऐका', hi: 'सुनिए', en: 'Listen' },
  isThisRight: { mr: 'हे बरोबर आहे का?', hi: 'क्या यह सही है?', en: 'Is this right?' },
  yes: { mr: 'होय', hi: 'हाँ', en: 'Yes' },
  no: { mr: 'नाही', hi: 'नहीं', en: 'No' },
  repeat: { mr: 'पुन्हा ऐका', hi: 'फिर सुनिए', en: 'Repeat' },
  whatNext: { mr: 'पुढे काय करायचे?', hi: 'आगे क्या करना है?', en: 'What next?' },
  addMore: { mr: 'आणखी जोडा', hi: 'और जोड़िए', en: 'Add more' },
  close: { mr: 'बंद करा', hi: 'बंद कीजिए', en: 'Close' },
  photo: { mr: 'फोटो', hi: 'फ़ोटो', en: 'Photo' },
  keypad: { mr: 'कीपॅड', hi: 'कीपैड', en: 'Keypad' },
  entries: { mr: 'नोंदी', hi: 'एंट्री', en: 'Entries' },
  back: { mr: 'मागे', hi: 'पीछे', en: 'Back' },
  next: { mr: 'पुढे', hi: 'आगे', en: 'Next' },
  delete: { mr: 'काढून टाका', hi: 'हटाइए', en: 'Delete' },
  deleteAsk: { mr: 'ही नोंद काढून टाकायची? ती परत मिळणार नाही.', hi: 'यह एंट्री हटाएँ? यह वापस नहीं आएगी।', en: 'Delete this entry? It cannot be brought back.' },
  keep: { mr: 'राहू द्या', hi: 'रहने दीजिए', en: 'Keep' },
  sendAgain: { mr: 'पुन्हा पाठवा', hi: 'फिर भेजिए', en: 'Send again' },
  check: { mr: 'तपासा', hi: 'जाँचिए', en: 'Check' },
  speakAgain: { mr: 'पुन्हा बोला', hi: 'फिर बोलिए', en: 'Speak again' },
  savedOnPhone: { mr: 'फोनमध्ये जतन', hi: 'फ़ोन में सेव', en: 'Saved on phone' },
  waitingToSync: { mr: 'पाठवण्याची वाट', hi: 'भेजना बाकी', en: 'Waiting to sync' },
  recordedCentrally: { mr: 'कार्यालयात नोंद', hi: 'दफ़्तर में दर्ज', en: 'Recorded centrally' },
  needsAttention: { mr: 'लक्ष द्या', hi: 'ध्यान दीजिए', en: 'Needs attention' },
  noEntries: { mr: 'या फोनवर नोंदी नाहीत', hi: 'इस फ़ोन में कोई एंट्री नहीं', en: 'No entries on this phone' },
  offline: { mr: 'नेटवर्क नाही. नोंद फोनमध्ये राहील.', hi: 'नेटवर्क नहीं है। एंट्री फ़ोन में रहेगी।', en: 'No network. Entries stay on this phone.' },
  signInAgain: { mr: 'पाठवण्यासाठी पुन्हा साइन इन करा', hi: 'भेजने के लिए फिर साइन इन कीजिए', en: 'Sign in again to send' },
  signOut: { mr: 'साइन आउट', hi: 'साइन आउट', en: 'Sign out' },
  signOutAnyway: { mr: 'तरीही साइन आउट', hi: 'फिर भी साइन आउट', en: 'Sign out anyway' },
  unsyncedWarning: { mr: 'नोंदी अजून पाठवलेल्या नाहीत. त्या फक्त या फोनमध्ये आहेत.', hi: 'एंट्री अभी भेजी नहीं गईं। वे सिर्फ़ इस फ़ोन में हैं।', en: 'entries have not been sent. They exist only on this phone.' },
  expired: { mr: 'नोंदी सात दिवसांत पाठवता आल्या नाहीत आणि काढल्या गेल्या.', hi: 'एंट्री सात दिन में नहीं भेजी जा सकीं और हटा दी गईं।', en: 'entries could not be sent within seven days and were removed.' },
  understood: { mr: 'समजले', hi: 'समझ गए', en: 'OK' },
  storageFull: { mr: 'फोनमध्ये जागा नाही. नोंद जतन झाली नाही.', hi: 'फ़ोन में जगह नहीं है। एंट्री सेव नहीं हुई।', en: 'The phone is full. The entry was not saved.' },
  notSaved: { mr: 'नोंद जतन झाली नाही. पुन्हा करा.', hi: 'एंट्री सेव नहीं हुई। फिर कीजिए।', en: 'The entry was not saved. Please try again.' },
  notSent: { mr: 'उत्तर पोहोचले नाही. पुन्हा दाबा.', hi: 'जवाब नहीं पहुँचा। फिर दबाइए।', en: 'Your answer did not get through. Press again.' },
  changed: { mr: 'कार्ड बदलले आहे. पुन्हा ऐका.', hi: 'कार्ड बदल गया है। फिर सुनिए।', en: 'The card has changed. Please listen again.' },
  notUnderstood: { mr: 'समजले नाही. पुन्हा बोला किंवा कीपॅड वापरा.', hi: 'समझ नहीं आया। फिर बोलिए या कीपैड इस्तेमाल कीजिए।', en: 'This was not understood. Speak again or use the keypad.' },
  micOff: { mr: 'माइक बंद आहे. कीपॅड वापरा.', hi: 'माइक बंद है। कीपैड इस्तेमाल कीजिए।', en: 'The microphone is off. Use the keypad.' },
  notHeard: { mr: 'आवाज ऐकू आला नाही', hi: 'आवाज़ सुनाई नहीं दी', en: 'I could not hear you' },
  notAvailable: { mr: 'उपलब्ध नाही', hi: 'उपलब्ध नहीं', en: 'not available' },
  noMaterials: { mr: 'साहित्याची यादी अजून आली नाही. एकदा नेटवर्कमध्ये उघडा.', hi: 'सामान की सूची अभी नहीं आई। एक बार नेटवर्क में खोलिए।', en: 'The material list has not arrived yet. Open this once with a network.' },
  whichMaterial: { mr: 'कोणते साहित्य?', hi: 'कौन सा सामान?', en: 'Which material?' },
  whichVendor: { mr: 'कोणाकडून आले?', hi: 'किसने भेजा?', en: 'Who sent it?' },
  skip: { mr: 'माहीत नाही', hi: 'पता नहीं', en: 'Not known' },
  howMany: { mr: 'किती?', hi: 'कितना?', en: 'How much?' },
  received: { mr: 'आले', hi: 'आया', en: 'received' },
  takePhoto: { mr: 'फोटो काढा', hi: 'फ़ोटो लीजिए', en: 'Take photo' },
  usePhoto: { mr: 'हा वापरा', hi: 'यह रखिए', en: 'Use this' },
  retake: { mr: 'पुन्हा काढा', hi: 'फिर लीजिए', en: 'Retake' },
  photoGood: { mr: 'चांगले दिसते', hi: 'ठीक दिख रहा है', en: 'Looks clear' },
  cameraOff: { mr: 'कॅमेरा उघडता आला नाही', hi: 'कैमरा नहीं खुला', en: 'The camera could not be opened' },
  openCamera: { mr: 'फोनचा कॅमेरा उघडा', hi: 'फ़ोन का कैमरा खोलिए', en: 'Open the phone camera' },
  photoSaved: { mr: 'फोटो फोनमध्ये जतन झाला', hi: 'फ़ोटो फ़ोन में सेव है', en: 'The photo is saved on this phone' },
  loading: { mr: 'थांबा…', hi: 'रुकिए…', en: 'One moment…' },
} as const satisfies Record<string, Record<Locale, string>>;

export type FieldKey = keyof typeof S;
export const fieldText = (key: FieldKey, locale: Locale): string => S[key][locale];

const NUMBER_LOCALE: Record<Locale, string> = { mr: 'mr-IN-u-nu-latn', hi: 'hi-IN-u-nu-latn', en: 'en-IN' };

export function fieldNumber(value: number, locale: Locale): string {
  return new Intl.NumberFormat(NUMBER_LOCALE[locale], { maximumFractionDigits: 2 }).format(value);
}

export function fieldTime(at: number, locale: Locale): string {
  return new Intl.DateTimeFormat(NUMBER_LOCALE[locale], {
    day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit',
  }).format(at);
}

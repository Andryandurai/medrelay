// Login page strings added by UI-POLISH D2 (EN + Tamil), registered at import time via addStrings under new
// `login.*` keys (addStrings never overwrites, so the shared login.demoHint stays as it is; the page uses
// login.hintPeople instead). Tamil strings need a native speaker's review.
import { addStrings } from '@/components/admin/addStrings'

addStrings(
  {
    login: {
      hintPeople:
        'One click signs you in. Each person sees and can do different things; switch any time from the menu at the top right.',
      orEmail: 'Or sign in with email',
      signingIn: 'Signing in as {{name}}…',
      live: {
        online: 'System online',
        simDate: 'Simulated date {{date}}',
        llm: 'Explanations: AI (LLM)',
        template: 'Explanations: template',
        label: 'System status',
      },
      judge: {
        title: 'Judging MedRelay? Take the 3-minute guided demo.',
        body: "Signs you in as the District Drug Officer and walks through the challenge's own example: risk → why → safe transfer → approval → delivery → impact.",
        start: 'Start guided demo',
        or: 'or pick a person below to explore freely',
      },
    },
  },
  {
    login: {
      hintPeople:
        'ஒரே சொடுக்கில் உள்நுழையலாம். ஒவ்வொருவரும் வெவ்வேறு விஷயங்களைப் பார்க்கவும் செய்யவும் முடியும்; மேல் வலது மெனுவில் எப்போது வேண்டுமானாலும் மாறலாம்.',
      orEmail: 'அல்லது மின்னஞ்சல் மூலம் உள்நுழையுங்கள்',
      signingIn: '{{name}} ஆக உள்நுழைகிறது…',
      live: {
        online: 'அமைப்பு இயங்குகிறது',
        simDate: 'உருவகத் தேதி {{date}}',
        llm: 'விளக்கங்கள்: AI (LLM)',
        template: 'விளக்கங்கள்: வார்ப்புரு',
        label: 'அமைப்பு நிலை',
      },
      judge: {
        title: 'MedRelay-ஐ மதிப்பிடுகிறீர்களா? 3 நிமிட வழிகாட்டும் டெமோவைப் பாருங்கள்.',
        body: 'உங்களை மாவட்ட மருந்து அலுவலராக உள்நுழைத்து, சவாலின் சொந்த உதாரணத்தின் வழியே அழைத்துச் செல்கிறது: அபாயம் → ஏன் → பாதுகாப்பான இடமாற்றம் → ஒப்புதல் → விநியோகம் → தாக்கம்.',
        start: 'வழிகாட்டும் டெமோவைத் தொடங்கு',
        or: 'அல்லது சுதந்திரமாக ஆராய கீழே ஒருவரைத் தேர்ந்தெடுங்கள்',
      },
    },
  },
)

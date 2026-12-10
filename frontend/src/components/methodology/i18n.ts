// "How it works" page strings (EN + Tamil), registered at import time under `methodology.*`.
import { addStrings } from '@/components/admin/addStrings'

addStrings(
  {
    methodology: {
      description:
        'Every engine in one place: the method, the formulas, the assumptions, how it is checked, and live numbers from the latest engine run.',
      label: 'Simulated data: every number below is computed from the latest engine run',
      glance: 'In 60 seconds',
      run: 'Latest engine run {{id}} · simulated date {{date}} · {{ms}} in {{steps}} steps',
      stepsAria: 'Engine steps and their durations: {{steps}}',
      data: {
        title: 'Data behind the numbers',
        facilities: 'Facilities',
        medicines: 'Medicines',
        coldChain: '{{n}} cold-chain',
        routes: 'Routes',
        batches: 'Batches',
        withStock: '{{n}} with stock',
        units: 'Units on hand',
        ledger: 'Ledger rows',
        consumption: 'Consumption rows',
        days: '{{from}} – {{to}}',
      },
      jump: 'Jump to an engine',
      technique: 'Technique',
      formulas: 'Formulas',
      assumptions: 'Assumptions',
      validation: 'How it is checked',
      live: 'Live numbers (latest run)',
      liveHint: 'Field names as the API returns them.',
      usedOn: 'Used on: {{page}}',
      pages: {
        forecasting: 'Models',
        risk: 'Command Centre',
        expiry: 'Expiry',
        optimisation: 'Redistribution Studio',
        procurement: 'Procurement',
        signals: 'Models (outbreak detection)',
        explanations: 'Redistribution Studio (Why?)',
        impact: 'Impact',
        governance: 'Data & trust',
      },
      selectedDetector:
        'Selected outbreak detector: {{method}} (precision {{p}}, recall {{r}}, F1 {{f1}}), chosen from {{n}} methods compared on the simulator’s ground truth.',
      storedDetector: 'Stored outbreak rows ({{methods}}): precision {{p}}, recall {{r}}, {{fa}} false alarms.',
      detectorWindow:
        'Scored {{from}} – {{to}}; in-sample: one seed, {{events}} outbreaks, and the same ground truth picks the method.',
      englishOnly: 'Engine details are in English.',
      cpsat:
        'This run: CP-SAT objective {{cp}} vs greedy {{gr}} ({{pct}} lower), {{cu}} vs {{gu}} units unmet, {{ct}} vs {{gt}} trips, but {{cw}} vs {{gw}} units of waste.',
      notes: {
        title: 'Method notes: the honest negatives',
        selection:
          'Forecasting: per-series model selection ties the simple class rule in a fair (nested) test; it does not beat it. The significance test is indicative (roughly a 10% test).',
        signals:
          'Outbreak detection: a look-ahead in the scan’s p-value was found in review and removed; the scan’s null is slightly anti-conservative; the method is chosen with simulated ground truth (in-sample, one seed).',
        impact:
          'Impact: MedRelay’s gain over static max-min comes from transfers; its forecast step alone is slightly worse at 90 days (no clear effect at 30 or 60), and the advantage does not grow with the horizon.',
        copilot:
          'Copilot: free-form questions are understood less reliably than the tested phrasings (a blind test is below target), so example questions and “Did you mean” suggestions guide the wording.',
        trust:
          'Audit chain: a full rewrite by someone with database access is caught only with a signed checkpoint receipt kept outside the system.',
      },
      references: 'References',
      referencesSource: 'Source: {{src}}',
      empty: 'No engine run yet. Run the engines (Scenario Lab → Recompute).',
      yes: 'yes',
      no: 'no',
    },
  },
  {
    methodology: {
      description:
        'ஒவ்வொரு இயந்திரமும் ஒரே இடத்தில்: முறை, சூத்திரங்கள், அனுமானங்கள், எப்படிச் சரிபார்க்கப்படுகிறது, சமீபத்திய இயந்திர ஓட்டத்தின் நேரடி எண்கள்.',
      label: 'உருவகத் தரவு: கீழே உள்ள ஒவ்வொரு எண்ணும் சமீபத்திய இயந்திர ஓட்டத்திலிருந்து கணக்கிடப்பட்டது',
      glance: '60 வினாடிகளில்',
      run: 'சமீபத்திய இயந்திர ஓட்டம் {{id}} · உருவகத் தேதி {{date}} · {{steps}} படிகளில் {{ms}}',
      stepsAria: 'இயந்திரப் படிகளும் அவற்றின் நேரமும்: {{steps}}',
      data: {
        title: 'எண்களுக்குப் பின்னால் உள்ள தரவு',
        facilities: 'மையங்கள்',
        medicines: 'மருந்துகள்',
        coldChain: '{{n}} குளிர்ச் சங்கிலி',
        routes: 'வழிகள்',
        batches: 'தொகுதிகள்',
        withStock: '{{n}} இருப்புடன்',
        units: 'கையிருப்பு அலகுகள்',
        ledger: 'பேரேட்டு வரிசைகள்',
        consumption: 'நுகர்வு வரிசைகள்',
        days: '{{from}} – {{to}}',
      },
      jump: 'ஒரு இயந்திரத்திற்குச் செல்',
      technique: 'நுட்பம்',
      formulas: 'சூத்திரங்கள்',
      assumptions: 'அனுமானங்கள்',
      validation: 'எப்படிச் சரிபார்க்கப்படுகிறது',
      live: 'நேரடி எண்கள் (சமீபத்திய ஓட்டம்)',
      liveHint: 'API தரும் புலப் பெயர்களே.',
      usedOn: 'பயன்படும் இடம்: {{page}}',
      pages: {
        forecasting: 'மாதிரிகள்',
        risk: 'கட்டளை மையம்',
        expiry: 'காலாவதி',
        optimisation: 'மறுபகிர்வு ஸ்டுடியோ',
        procurement: 'கொள்முதல்',
        signals: 'மாதிரிகள் (பரவல் கண்டறிதல்)',
        explanations: 'மறுபகிர்வு ஸ்டுடியோ (ஏன்?)',
        impact: 'தாக்கம்',
        governance: 'தரவு & நம்பிக்கை',
      },
      selectedDetector:
        'தேர்ந்த பரவல் கண்டறிவான்: {{method}} (துல்லியம் {{p}}, மீட்பு {{r}}, F1 {{f1}}), உருவகத்தின் உண்மைத் தரவில் ஒப்பிட்ட {{n}} முறைகளிலிருந்து தேர்ந்தெடுக்கப்பட்டது.',
      storedDetector: 'சேமிக்கப்பட்ட பரவல் வரிசைகள் ({{methods}}): துல்லியம் {{p}}, மீட்பு {{r}}, {{fa}} தவறான எச்சரிக்கைகள்.',
      detectorWindow:
        'மதிப்பிட்ட காலம் {{from}} – {{to}}; மாதிரிக்குள்: ஒரு விதை, {{events}} பரவல்கள், முறையைத் தேர்ந்தெடுப்பதும் அதே உண்மைத் தரவே.',
      englishOnly: 'இயந்திர விவரங்கள் (முறை, சூத்திரங்கள், அனுமானங்கள்) ஆங்கிலத்தில் மட்டும் உள்ளன; எண்கள் நேரடியானவை.',
      cpsat:
        'இந்த ஓட்டம்: CP-SAT இலக்கு மதிப்பு {{cp}}, பேராசை முறை {{gr}} ({{pct}} குறைவு), பூர்த்தியாகாத அலகுகள் {{cu}} எதிர் {{gu}}, பயணங்கள் {{ct}} எதிர் {{gt}}, ஆனால் வீணடிப்பு {{cw}} எதிர் {{gw}} அலகுகள்.',
      notes: {
        title: 'முறைக் குறிப்புகள்: நேர்மையான எதிர்மறைகள்',
        selection:
          'கணிப்பு: நியாயமான (உள்ளமைந்த) சோதனையில் தொடர்வாரியான மாதிரித் தேர்வு எளிய வகை விதிக்குச் சமம்; அதை விஞ்சவில்லை. குறிப்பிடத்தன்மைச் சோதனை சுட்டிக்காட்டல் மட்டுமே (ஏறத்தாழ 10% சோதனை).',
        signals:
          'பரவல் கண்டறிதல்: ஸ்கேனின் p-மதிப்பில் இருந்த எதிர்காலப் பார்வை மறுஆய்வில் கண்டறிந்து நீக்கப்பட்டது; ஸ்கேனின் வெற்றுப் பரவல் சற்று தாராளமானது; முறை உருவக உண்மைத் தரவைக் கொண்டு தேர்ந்தெடுக்கப்படுகிறது (மாதிரிக்குள், ஒரு விதை).',
        impact:
          'தாக்கம்: நிலையான அதிக–குறையை விட MedRelay இன் ஆதாயம் இடமாற்றங்களிலிருந்து வருகிறது; அதன் கணிப்புப் படி மட்டும் 90 நாட்களில் சற்று மோசம் (30 அல்லது 60 நாட்களில் தெளிவான விளைவு இல்லை); முன்னிலை காலவரம்புடன் வளர்வதில்லை.',
        copilot:
          'உதவியாளர்: சோதித்த சொற்றொடர்களை விடத் தன்னிச்சையான கேள்விகள் குறைவான நம்பகத்தன்மையுடன் புரிந்துகொள்ளப்படுகின்றன (மறைமுகச் சோதனை இலக்குக்குக் கீழ்), எனவே எடுத்துக்காட்டுக் கேள்விகளும் “இதைக் கேட்டீர்களா” பரிந்துரைகளும் சொல்லாடலை வழிநடத்துகின்றன.',
        trust:
          'தணிக்கைச் சங்கிலி: தரவுத்தள அணுகல் உள்ள ஒருவர் முழுவதையும் மாற்றி எழுதினால், அமைப்புக்கு வெளியே வைத்த கையொப்பமிட்ட சோதனைச்சாவடி ரசீது மூலம் மட்டுமே கண்டறியப்படும்.',
      },
      references: 'மேற்கோள்கள்',
      referencesSource: 'மூலம்: {{src}}',
      empty: 'இன்னும் இயந்திர ஓட்டம் இல்லை. இயந்திரங்களை இயக்கவும் (சூழ்நிலை ஆய்வகம் → மீண்டும் கணக்கிடு).',
      yes: 'ஆம்',
      no: 'இல்லை',
    },
  },
)

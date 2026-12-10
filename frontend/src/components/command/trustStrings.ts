// Data-trust strings (EN + Tamil) for the Command Centre indicator and the Facility page card, under `dqTrust.*`.
// No data numbers live here: scores, counts and the formula text come from GET /quality/summary and /quality/issues.
import { addStrings } from '@/components/admin/addStrings'

addStrings(
  {
    dqTrust: {
      title: 'Data trust',
      indicatorLabel: 'Data trust',
      districtMean: 'mean of {{count}} facilities',
      yourFacility: 'your facility',
      lowest: 'lowest {{score}} · {{name}}',
      issues_zero: 'no data issues',
      issues_one: '{{count}} data issue',
      issues_other: '{{count}} data issues',
      indicatorAria: 'Data trust {{score}} out of 100 ({{scope}}); {{issues}}; {{lowest}}. Open Data and trust.',
      outOf: '/ 100',
      cardDesc: 'How far the latest engine run can trust this facility’s stock and consumption records.',
      explain:
        'The score starts at 100. Each kind of data problem found in the latest run lowers it by severity, with a cap per kind, so one noisy check cannot zero a facility.',
      formula: 'Formula',
      issuesTitle: 'Issues found in the latest run',
      noIssues: 'No data-quality issues for this facility in the latest run.',
      honest:
        'The simulator writes consistent ledgers, so few issues are expected here; these checks matter most for uploaded or real data.',
      allFacilities: 'All facilities',
      notScored: 'This facility has no trust score in the latest run.',
      scoped: 'Data trust for other facilities is visible to network roles only.',
      error: 'Data trust could not be loaded.',
      severity: { HIGH: 'High', MEDIUM: 'Medium', LOW: 'Low' },
      kind: {
        NEGATIVE_BALANCE: 'Negative running stock',
        ISSUE_EXCEEDS_STOCK: 'Issue larger than stock',
        BALANCE_MISMATCH: 'Ledger does not add up',
        EXPIRY_BEFORE_RECEIPT: 'Expiry before receipt',
        LARGE_ADJUSTMENT: 'Unusually large adjustment',
        CONSUMPTION_OUTLIER: 'Unusual consumption day',
        STALE_FACILITY: 'Data not updated',
        FUTURE_DATED: 'Future-dated rows',
      },
      kindHelp: {
        NEGATIVE_BALANCE: 'The running stock of this medicine went below zero in the ledger.',
        ISSUE_EXCEEDS_STOCK: 'An issue was larger than the batch balance just before it.',
        BALANCE_MISMATCH: 'A batch’s ledger rows do not add up to its recorded stock.',
        EXPIRY_BEFORE_RECEIPT: 'A batch expires on or before the day it was received.',
        LARGE_ADJUSTMENT:
          'A stock adjustment far larger than usual (robust z-score across all adjustments). It may be a real recount: check it.',
        CONSUMPTION_OUTLIER:
          'A day’s consumption far from this series’ usual level (robust z-score), or a negative quantity.',
        STALE_FACILITY: 'No new data from this facility for longer than the staleness limit.',
        FUTURE_DATED: 'Rows dated after the simulated today.',
      },
      detail: {
        qty: 'Quantity',
        days_of_demand: 'Days of demand',
        robust_z: 'Robust z',
        ledger_id: 'Ledger row',
        min_balance: 'Lowest balance',
        issued: 'Issued',
        balance_before: 'Balance before',
        days_since_update: 'Days since update',
      },
    },
  },
  {
    dqTrust: {
      title: 'தரவு நம்பகத்தன்மை',
      indicatorLabel: 'தரவு நம்பகம்',
      districtMean: '{{count}} மையங்களின் சராசரி',
      yourFacility: 'உங்கள் மையம்',
      lowest: 'குறைந்தது {{score}} · {{name}}',
      issues_zero: 'தரவுச் சிக்கல் இல்லை',
      issues_one: '{{count}} தரவுச் சிக்கல்',
      issues_other: '{{count}} தரவுச் சிக்கல்கள்',
      indicatorAria: 'தரவு நம்பகம் 100-க்கு {{score}} ({{scope}}); {{issues}}; {{lowest}}. தரவு மற்றும் நம்பகம் பக்கத்தைத் திற.',
      outOf: '/ 100',
      cardDesc: 'கடைசி இயந்திர இயக்கம் இந்த மையத்தின் இருப்பு மற்றும் நுகர்வுப் பதிவுகளை எவ்வளவு நம்பலாம்.',
      explain:
        'மதிப்பெண் 100-இல் தொடங்குகிறது. கடைசி இயக்கத்தில் கண்ட ஒவ்வொரு வகைச் சிக்கலும் தீவிரத்தின்படி அதைக் குறைக்கிறது; ஒவ்வொரு வகைக்கும் உச்சவரம்பு உண்டு, எனவே ஒரு சோதனை மட்டும் மையத்தைப் பூஜ்ஜியமாக்க முடியாது.',
      formula: 'சூத்திரம்',
      issuesTitle: 'கடைசி இயக்கத்தில் கண்ட சிக்கல்கள்',
      noIssues: 'கடைசி இயக்கத்தில் இந்த மையத்திற்குத் தரவுத் தரச் சிக்கல் இல்லை.',
      honest:
        'உருவகப்படுத்தி சீரான பதிவேடுகளை எழுதுகிறது, எனவே இங்கு சிக்கல்கள் குறைவு; பதிவேற்றிய அல்லது உண்மையான தரவுக்கே இந்தச் சோதனைகள் முக்கியம்.',
      allFacilities: 'அனைத்து மையங்கள்',
      notScored: 'கடைசி இயக்கத்தில் இந்த மையத்திற்கு நம்பக மதிப்பெண் இல்லை.',
      scoped: 'மற்ற மையங்களின் தரவு நம்பகம் வலையமைப்புப் பணியாளர்களுக்கு மட்டுமே தெரியும்.',
      error: 'தரவு நம்பகத்தை ஏற்ற முடியவில்லை.',
      severity: { HIGH: 'அதிகம்', MEDIUM: 'நடுத்தரம்', LOW: 'குறைவு' },
      kind: {
        NEGATIVE_BALANCE: 'எதிர்மறை இருப்பு',
        ISSUE_EXCEEDS_STOCK: 'இருப்பை விடப் பெரிய வழங்கல்',
        BALANCE_MISMATCH: 'பதிவேடு கூட்டல் பொருந்தவில்லை',
        EXPIRY_BEFORE_RECEIPT: 'பெறுவதற்கு முன் காலாவதி',
        LARGE_ADJUSTMENT: 'வழக்கத்திற்கு மாறான பெரிய சரிசெய்தல்',
        CONSUMPTION_OUTLIER: 'வழக்கத்திற்கு மாறான நுகர்வு நாள்',
        STALE_FACILITY: 'தரவு புதுப்பிக்கப்படவில்லை',
        FUTURE_DATED: 'எதிர்காலத் தேதி வரிசைகள்',
      },
      kindHelp: {
        NEGATIVE_BALANCE: 'பதிவேட்டில் இந்த மருந்தின் இருப்பு பூஜ்ஜியத்திற்குக் கீழே சென்றது.',
        ISSUE_EXCEEDS_STOCK: 'ஒரு வழங்கல் அதற்கு முந்தைய தொகுப்பு இருப்பை விடப் பெரியது.',
        BALANCE_MISMATCH: 'ஒரு தொகுப்பின் பதிவேட்டு வரிசைகள் பதிவான இருப்புடன் பொருந்தவில்லை.',
        EXPIRY_BEFORE_RECEIPT: 'ஒரு தொகுப்பு பெறப்பட்ட நாளிலோ அதற்கு முன்போ காலாவதியாகிறது.',
        LARGE_ADJUSTMENT:
          'வழக்கத்தை விட மிகப் பெரிய இருப்புச் சரிசெய்தல் (அனைத்துச் சரிசெய்தல்களிலும் வலுவான z-மதிப்பு). இது உண்மையான மறுகணக்காக இருக்கலாம்: சரிபார்க்கவும்.',
        CONSUMPTION_OUTLIER:
          'இந்தத் தொடரின் வழக்கமான அளவிலிருந்து வெகு தொலைவிலான ஒரு நாள் நுகர்வு (வலுவான z-மதிப்பு), அல்லது எதிர்மறை அளவு.',
        STALE_FACILITY: 'தேக்க வரம்பை விட நீண்ட காலமாக இந்த மையத்திலிருந்து புதிய தரவு இல்லை.',
        FUTURE_DATED: 'உருவகப்படுத்திய இன்றைய நாளுக்குப் பிறகான தேதியுடைய வரிசைகள்.',
      },
      detail: {
        qty: 'அளவு',
        days_of_demand: 'தேவை நாட்கள்',
        robust_z: 'வலுவான z',
        ledger_id: 'பதிவேட்டு வரிசை',
        min_balance: 'குறைந்த இருப்பு',
        issued: 'வழங்கியது',
        balance_before: 'முந்தைய இருப்பு',
        days_since_update: 'புதுப்பித்து ஆன நாட்கள்',
      },
    },
  },
)

// Medicine-detail backtest strings (EN + Tamil), registered at import time under `fcBacktest.*`.
// No data numbers live here; every value comes from GET /models/backtest/{facility}/{medicine}.
import { addStrings } from '@/components/admin/addStrings'

addStrings(
  {
    fcBacktest: {
      title: 'How well this forecast did',
      description:
        'Rolling-origin backtest of the selected model on the last {{folds}} windows of {{h}} days ({{n}} days scored).',
      selected: 'Selected model',
      demandClass: 'Demand class',
      pinball: 'Mean pinball loss',
      pinballHint: 'Average quantile loss of P10, P50 and P90 (units per day; lower is better).',
      crps: 'CRPS (approx.)',
      crpsHint: 'Approximated from three quantiles: compare models on the same data, not as an absolute number.',
      mase: 'MASE',
      maseHint: 'Error relative to the in-sample seasonal-naive error (below 1 = better than naive).',
      wape: 'WAPE',
      p10cov: 'P10 coverage',
      p90cov: 'P90 coverage',
      covHint:
        'Share of actual days at or below the quantile (ideal: 10% for P10, 90% for P90). Before → after calibration.',
      fva: 'Value added vs seasonal naive',
      fvaHint: 'Pinball-loss improvement over “same day last week” with its own calibrated bands.',
      beforeAfter: '{{before}} → {{after}}',
      dmSig: 'Better than seasonal naive (Diebold–Mariano p = {{p}})',
      dmNot: 'Not significantly better than seasonal naive (p = {{p}})',
      dmNote:
        'Indicative only: {{n}} overlapping backtest days make this test reject more often than its nominal level, and the folds were also used to choose the model.',
      candidates: 'Candidates scored on the same folds',
      colModel: 'Model',
      colRank: 'Rank',
      colPinball: 'Pinball',
      colP90: 'P90 cov.',
      colAllowed: 'Allowed',
      allowedYes: 'Allowed for {{cls}} demand',
      allowedNo: 'Not allowed for {{cls}} demand',
      chosen: 'Selected',
      ruleKept:
        'Best on these folds: {{best}}. The engine keeps the class default unless another allowed model is at least 5% better, because {{n}} days per series make small differences noise.',
      ruleNotAllowed:
        'Best on these folds: {{best}}, which is not allowed for {{cls}} demand. Among the allowed models the engine keeps the class default unless another is at least 5% better, because {{n}} days per series make small differences noise.',
      ruleSame: 'The selected model is also the best of all candidates on these folds.',
      honest:
        'Honest note: across all series, choosing a model per series does not beat the simple class rule on this simulated data (the nested check ties). The scoreboard explains the choice; it is not a claimed gain.',
      chartTitle: 'Backtest folds: forecast made before each window vs what happened',
      chartSummary:
        'Backtest chart: {{folds}} folds from {{from}} to {{to}}; actual demand as dots, the calibrated P10–P90 band, the P50 line and the seasonal-naive forecast.',
      actual: 'Actual',
      naive: 'Seasonal naive',
      p50Note:
        'P50 is the model’s point forecast (the stock engines add it up day by day), not a separately calibrated median.',
      intermittentNote:
        'For {{cls}} demand the P10 coverage cannot fall to 10%: on the many zero-demand days any non-negative P10 counts as covered.',
      openViewer: 'Open the backtest viewer',
      noData: 'No backtest for this series in the latest engine run.',
      error: 'The backtest could not be loaded.',
    },
  },
  {
    fcBacktest: {
      title: 'இந்தக் கணிப்பு எவ்வளவு சரியாக இருந்தது',
      description:
        'தேர்ந்த மாதிரியின் சுழலும்-தொடக்க பின்சோதனை: கடைசி {{folds}} சாளரங்கள் × {{h}} நாட்கள் ({{n}} நாட்கள் மதிப்பிடப்பட்டன).',
      selected: 'தேர்ந்த மாதிரி',
      demandClass: 'தேவை வகை',
      pinball: 'சராசரி பின்பால் இழப்பு',
      pinballHint: 'P10, P50, P90 அளவு இழப்பின் சராசரி (நாளுக்கு அலகுகள்; குறைவு சிறந்தது).',
      crps: 'CRPS (தோராயம்)',
      crpsHint: 'மூன்று அளவுகளிலிருந்து தோராயமாக்கப்பட்டது: ஒரே தரவில் மாதிரிகளை ஒப்பிட மட்டும்.',
      mase: 'MASE',
      maseHint: 'பருவகால-எளிய முறையின் பிழையுடன் ஒப்பிட்ட பிழை (1-க்குக் கீழ் = சிறந்தது).',
      wape: 'WAPE',
      p10cov: 'P10 உள்ளடக்கம்',
      p90cov: 'P90 உள்ளடக்கம்',
      covHint:
        'அளவுக்குக் கீழ் அல்லது சமமாக இருந்த உண்மை நாட்களின் பங்கு (இலக்கு: P10-க்கு 10%, P90-க்கு 90%). அளவீட்டுக்கு முன் → பின்.',
      fva: 'பருவகால-எளிய முறையை விட கூடுதல் மதிப்பு',
      fvaHint: '“கடந்த வாரம் இதே நாள்” முறையை விட பின்பால் இழப்பில் முன்னேற்றம்.',
      beforeAfter: '{{before}} → {{after}}',
      dmSig: 'பருவகால-எளிய முறையை விடச் சிறந்தது (டீபோல்ட்–மரியானோ p = {{p}})',
      dmNot: 'பருவகால-எளிய முறையை விடக் குறிப்பிடத்தக்க அளவில் சிறந்ததல்ல (p = {{p}})',
      dmNote:
        'குறிப்புக்கு மட்டும்: {{n}} ஒன்றுடன் ஒன்று சார்ந்த பின்சோதனை நாட்கள் இந்தச் சோதனையை அதன் பெயரளவை விட அடிக்கடி நிராகரிக்கச் செய்கின்றன; மாதிரியைத் தேர்ந்தெடுக்கவும் இதே பகுதிகள் பயன்பட்டன.',
      candidates: 'அதே பகுதிகளில் மதிப்பிட்ட மாதிரிகள்',
      colModel: 'மாதிரி',
      colRank: 'தரம்',
      colPinball: 'பின்பால்',
      colP90: 'P90 உள்.',
      colAllowed: 'அனுமதி',
      allowedYes: '{{cls}} தேவைக்கு அனுமதி உண்டு',
      allowedNo: '{{cls}} தேவைக்கு அனுமதி இல்லை',
      chosen: 'தேர்ந்தது',
      ruleKept:
        'இந்தப் பகுதிகளில் சிறந்தது: {{best}}. அனுமதிக்கப்பட்ட வேறொரு மாதிரி குறைந்தது 5% சிறப்பாக இல்லாவிட்டால் இயந்திரம் வகையின் இயல்பு மாதிரியை வைத்திருக்கும்; ஒரு தொடருக்கு {{n}} நாட்களில் சிறிய வேறுபாடுகள் இரைச்சல்.',
      ruleNotAllowed:
        'இந்தப் பகுதிகளில் சிறந்தது: {{best}}; ஆனால் {{cls}} தேவைக்கு அது அனுமதிக்கப்படவில்லை. அனுமதிக்கப்பட்ட மாதிரிகளில் வேறொன்று குறைந்தது 5% சிறப்பாக இல்லாவிட்டால் இயந்திரம் வகையின் இயல்பு மாதிரியை வைத்திருக்கும்; ஒரு தொடருக்கு {{n}} நாட்களில் சிறிய வேறுபாடுகள் இரைச்சல்.',
      ruleSame: 'தேர்ந்த மாதிரியே இந்தப் பகுதிகளில் அனைத்திலும் சிறந்தது.',
      honest:
        'நேர்மையான குறிப்பு: அனைத்துத் தொடர்களிலும், தொடருக்குத் தொடர் மாதிரி தேர்வு இந்த உருவகப்படுத்திய தரவில் எளிய வகை விதியை வெல்லவில்லை (சமநிலை). இந்த அட்டவணை தேர்வை விளக்குகிறது; லாபம் என்று கூறவில்லை.',
      chartTitle: 'பின்சோதனைப் பகுதிகள்: ஒவ்வொரு சாளரத்திற்கும் முன் செய்த கணிப்பு எதிர் நடந்தது',
      chartSummary:
        'பின்சோதனை வரைபடம்: {{from}} முதல் {{to}} வரை {{folds}} பகுதிகள்; உண்மைத் தேவை புள்ளிகளாக, அளவீடு செய்த P10–P90 பட்டை, P50 கோடு மற்றும் பருவகால-எளிய கணிப்பு.',
      actual: 'உண்மை',
      naive: 'பருவகால-எளிய முறை',
      p50Note:
        'P50 என்பது மாதிரியின் புள்ளிக் கணிப்பு (இருப்பு இயந்திரங்கள் அதை நாள்தோறும் கூட்டுகின்றன); தனியாக அளவீடு செய்த இடைநிலை அல்ல.',
      intermittentNote:
        '{{cls}} தேவைக்கு P10 உள்ளடக்கம் 10%-க்கு இறங்க முடியாது: பல பூஜ்ஜியத் தேவை நாட்களில் எந்த எதிர்மறையற்ற P10-உம் உள்ளடக்கியதாகக் கணக்கிடப்படுகிறது.',
      openViewer: 'பின்சோதனைக் காட்சியைத் திற',
      noData: 'கடைசி இயந்திர இயக்கத்தில் இந்தத் தொடருக்குப் பின்சோதனை இல்லை.',
      error: 'பின்சோதனையை ஏற்ற முடியவில்லை.',
    },
  },
)

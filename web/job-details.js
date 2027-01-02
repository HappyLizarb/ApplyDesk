// Currency codes match applydesk/job_details.py, which decides what counts as pay.
const currencyCodes = 'USD EUR GBP CAD AUD NZD CHF SGD HKD JPY CNY RMB INR KRW TWD SEK NOK DKK ISK PLN CZK HUF RON BGN TRY ILS AED SAR QAR EGP ZAR NGN KES MAD BRL MXN ARS CLP COP PEN THB VND IDR MYR PHP UAH PKR BDT LKR';
const symbolCodes = {'US$':'USD','CA$':'CAD','C$':'CAD','A$':'AUD','AU$':'AUD','NZ$':'NZD','S$':'SGD','HK$':'HKD','NT$':'TWD','MX$':'MXN','R$':'BRL',
  '€':'EUR','£':'GBP','₹':'INR',RS:'INR','₩':'KRW','원':'KRW',RMB:'CNY','元':'CNY','円':'JPY','₪':'ILS','₺':'TRY','₫':'VND','฿':'THB','₱':'PHP','₦':'NGN','₴':'UAH','ZŁ':'PLN','KČ':'CZK',RM:'MYR',RP:'IDR'};
const currencies = new Set(currencyCodes.split(' '));
const currencyPattern = currencyCodes.replaceAll(' ', '|');
const code = `(?<![a-z])(?:${currencyPattern})(?![a-z])`;
const before = `(?:(?<![a-z])(?:US|CA|C|AU|A|NZ|S|HK|NT|MX|R)\\$|[$€£¥₹₩₪₺₫฿₱₦₴]|${code}|(?<![a-z])(?:RM|Rp|Rs|kr)\\.?(?=\\s?\\d))(?:\\s?[$€£¥₹])?`;
const after = `(?:[$€£¥₹₩₪₺₫฿₱₦₴](?!\\s*\\d)|(?:${currencyPattern}|zł|Kč|kr|円|元|원)(?![a-z]))`;
const numberPattern = "(?:\\d{1,3}(?:[ \\u00a0\\u202f'’]\\d{3}){1,4}(?!\\d|[.,]\\d{3})(?:[.,]\\d{1,2}(?!\\d))?|\\d{1,12}(?:,\\d{1,6}){0,5}(?:\\.\\d{1,6}){0,4}(?:,\\d{1,2}(?!\\d))?)(?!\\d|[.,]\\d)";
const scalePattern = '(?:thousand|million|billion|lakhs?|lacs?|crores?|lpa|bn|[kmb万萬만])';
const scaleSuffix = new RegExp(scalePattern + '$', 'i');
const amountPattern = `${numberPattern}(?:\\s{0,4}${scalePattern}(?![a-z]))?`;
const ratePattern = '(?:/\\s{0,4}(?:hr|hour|yr|year|mo|month|wk|week)\\b|(?:per|an?) (?:hour|year|month|week)\\b|per annum\\b|p\\.\\s?a\\.)';
const moneyPattern = new RegExp(`(?<currency>${before})?\\s{0,4}(?<![\\d.,])(?<low>${amountPattern})(?:\\s{0,4}(?<lowCurrency>${after}))?(?:\\s{0,4}(?<lowPeriod>${ratePattern}))?(?:\\s{0,4}(?:[-–—~〜～]|to|bis|à)\\s{0,4}(?<highCurrency>${before})?\\s{0,4}(?<high>${amountPattern})(?:\\s{0,4}(?<suffixCurrency>${after}))?(?:\\s{0,4}(?<highPeriod>${ratePattern}))?)?`, 'gi');
const betweenPattern = new RegExp(`\\b(?:between|zwischen|entre)\\s{1,4}((?:${before})?\\s{0,4}${amountPattern}(?:\\s{0,4}${after})?)\\s{1,4}(?:and|und|et|y)\\s{1,4}(?=(?:${before})?\\s{0,4}\\d)`, 'gi');
const businessAmount = /\b(?:valued at|valuation|raised|revenue|funding|budgets?)\b/i;
const periods = [
  ['hr', /\b(?:hourly|(?:per|an) hour|stunde|heure)\b|\/\s*(?:hr|hour)\b|時給/i],
  ['yr', /\b(?:annual(?:ly)?|yearly|(?:per|a) year|per annum|jahr|jährlich|jahresgehalt|par an|annuel(?:le)?|al año|anual|ctc)\b|lpa\b|\bp\.\s?a\.|\/\s*(?:yr|year)\b|年収|年俸|年薪|연봉/i],
  ['mo', /\b(?:monthly|(?:per|a) month|monat|monatlich|par mois|mensuel(?:le)?|al mes|mensual)\b|\/\s*(?:mo|month)\b|月給|月薪/i],
  ['wk', /\b(?:weekly|(?:per|a) week)\b|\/\s*(?:wk|week)\b/i],
];
const scales = [[/(?:k|thousand)$/i, 1e3], [/(?:m|million)$/i, 1e6], [/(?:lakhs?|lacs?|lpa)$/i, 1e5], [/crores?$/i, 1e7], [/[万萬만]$/, 1e4]];

// A named currency such as CAD beats the bare "$" beside it; a bare "$" or "¥" stays as posted.
function currencyOf(...marks) {
  const written = marks.filter(Boolean).map(mark => mark.toUpperCase());
  for (const mark of written) {
    const named = mark.match(/[A-Z]{3}/)?.[0] || mark.replace(/[.\s]/g, '');
    const known = symbolCodes[named] || (currencies.has(named) ? named : '');
    if (known) return known;
  }
  return written[0]?.includes('KR') ? 'kr' : written[0] || '';
}

function currencyLabel(currency) {
  if (currency === 'SGD') return 'S$';
  if (!/^[A-Z]{3}$/.test(currency)) return currency === 'kr' ? 'kr ' : currency;
  const symbol = new Intl.NumberFormat('en-US', {style: 'currency', currency}).formatToParts(0).find(part => part.type === 'currency').value;
  return /[a-z]$/i.test(symbol) ? symbol + ' ' : symbol;
}

// Read 80,000, 80.000, 80 000 and 80'000 alike; NaN marks digits grouped in no known way.
function numberValue(text) {
  const digits = text.replace(/[\s'’]/g, '');
  if (/^\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?$/.test(digits)) return Number(digits.replaceAll('.', '').replace(',', '.'));
  if (/^\d+,\d{1,2}$/.test(digits)) return Number(digits.replace(',', '.'));
  return /^\d+(?:\.\d+)?$|^\d{1,3}(?:,\d{2,3})*,\d{3}(?:\.\d+)?$/.test(digits) ? Number(digits.replaceAll(',', '')) : NaN;
}

// Expand explicit shorthand without converting currencies or pay periods.
function amountLabel(value, currency) {
  const written = value.match(/^[\d.,'’\s]+/)[0].trim(), number = numberValue(written);
  const multiplier = scales.find(([pattern]) => pattern.test(value))?.[1] || 1;
  const amount = number * multiplier, decimals = Number.isInteger(amount) ? 0 : 2;
  const shown = Number.isNaN(number) ? written : amount.toLocaleString(currency === 'INR' ? 'en-IN' : 'en-US', {minimumFractionDigits: decimals, maximumFractionDigits: 2});
  return currencyLabel(currency) + shown;
}

// Never borrow a period from another amount or sentence.
function payPeriod(block, match, next, leading) {
  const explicit = match.groups.lowPeriod || match.groups.highPeriod;
  const trailing = block.slice(match.index + match[0].length, next?.index).split(/;|\.\s/)[0];
  const context = explicit || `${leading} ${match[0]} ${trailing}`;
  const candidates = periods.filter(([,pattern]) => pattern.test(context));
  return candidates.length === 1 ? '/' + candidates[0][0] : '';
}

// A written pay period in its short form, such as /hr for "per hour"; one in no known form stays as posted.
function shortPeriod(written) {
  const known = periods.find(([,pattern]) => pattern.test(written));
  return known ? '/' + known[0] : written;
}

// Shared shorthand in "$80–100k" applies to both bounds; in "$900–1k" the larger number is already written out.
function rangeLabel(groups, currency, period) {
  const high = groups.high?.trim(), suffix = high?.match(scaleSuffix)?.[0], written = groups.low.trim();
  const shared = suffix && /^\d{1,3}(?:\.\d+)?$/.test(written) && !(Number(written) > numberValue(high.match(/^[\d.,'’\s]+/)[0].trim()));
  const first = amountLabel(shared ? written + suffix : written, currency), last = high ? amountLabel(high, currency) : first;
  const [lowPeriod, highPeriod] = [groups.lowPeriod, groups.highPeriod].map(text => text && shortPeriod(text));
  if (lowPeriod && highPeriod && lowPeriod !== highPeriod) return first + lowPeriod + '–' + last + highPeriod;
  return first + (last === first ? '' : '–' + last) + period;
}

// Keep numeric pay statements; source prose stays internal.
function compactPay(source) {
  const block = source.replace(betweenPattern, '$1 to ');
  const matches = [...block.matchAll(moneyPattern)], labels = [];
  let stated = '';
  for (const [index, match] of matches.entries()) {
    const {low, high, currency, lowCurrency, highCurrency, suffixCurrency} = match.groups;
    const indian = /(?:lakhs?|lacs?|lpa|crores?)$/i.test(high || low) ? 'INR' : '';
    const unit = currencyOf(currency, lowCurrency, highCurrency, suffixCurrency) || indian;
    const previous = matches[index - 1];
    const leading = block.slice(previous ? previous.index + previous[0].length : 0, match.index).split(/;|\.\s/).at(-1);
    if (/(?:billion|bn|b)$/i.test(high || low) || businessAmount.test(leading)) continue;
    if (!unit && (!high || /^(?:19|20)\d{2}$/.test(low.trim()) || !/[,km]|\d{4}/i.test(low))) continue;
    stated = unit || stated;
    const qualifier = block.slice(0, match.index).match(/\b(up to|at least|starting at|from)\s*$/i)?.[1];
    const bound = !high && qualifier ? (/up to/i.test(qualifier) ? '≤' : '≥') : '';
    labels.push(bound + rangeLabel(match.groups, stated, payPeriod(block, match, matches[index + 1], leading)));
  }
  return labels.length ? labels : /\bunpaid\b/i.test(block) ? ['Unpaid'] : [];
}

// Exact source compensation stays stored; only its presentation is shortened.
export function compensationLabel(text = '') {
  const labels = [];
  let heading = '';
  for (const block of text.split(/\n\s*\n/)) {
    const values = compactPay(heading + block);
    labels.push(...values);
    heading = !values.length && /^(?:annual|hourly|monthly|weekly)\s+(?:salary|pay|compensation)(?: range)?\s*:?\s*$/i.test(block.trim()) ? block + '\n' : '';
  }
  return [...new Set(labels)].join('\n');
}

// Copied DOM paragraphs and existing list items become one bullet each.
export function descriptionItems(text = '') {
  return text.split(/\r?\n/).map(line => line.trim().replace(/^(?:[-*–—]\s+|[•·●▪◦‣]\s*|\d+[.)]\s+)/, '')).filter(Boolean);
}

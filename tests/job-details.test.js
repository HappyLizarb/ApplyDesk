import assert from 'node:assert/strict';
import {compensationLabel, descriptionItems} from '../web/job-details.js';

// Presentation keeps the posted numbers and units without exposing source paragraphs.
const salaries = [
  ['Annual Compensation Range: $80,000 - $105,000', '$80,000–$105,000/yr'],
  ['Total Compensation Package: $110,000-$150,000 annually. This includes retirement and health benefits.', '$110,000–$150,000/yr'],
  ['The hourly rate range for this position is $35- $35.', '$35/hr'],
  ['Pay: $0/hour', '$0/hr'],
  ['Salary: USD 80k to 105k per year', '$80,000–$105,000/yr'],
  ['Salary: £60,000–£80,000 per annum', '£60,000–£80,000/yr'],
  ['Pay: CAD 40–50 per hour', 'CA$40–CA$50/hr'],
  ['Monthly pay: €5,000–€6,000', '€5,000–€6,000/mo'],
  ['Pay: $32.50/hr', '$32.50/hr'],
  ['Annual salary up to $100,000', '≤$100,000/yr'],
  ['Salary: $90,000', '$90,000'],
  ['Salary: 80000–100000 annually', '80,000–100,000/yr'],
  ['Salary: $80,000/yr\n\nSalary: $80,000/yr', '$80,000/yr'],
  ['Salary: $80,000/yr\n\nSalary: $90,000/yr', '$80,000/yr\n$90,000/yr'],
  ['Compensation: unpaid', 'Unpaid'],
  ['Salary competitive; 401(k) match 5%.', ''],
  ['Published 2024–2025', ''],
  ['Salary: $90,000. Employees receive a $500 stipend per month.', '$90,000\n$500/mo'],
  ['Signing bonus: $5,000. Base salary: $100,000 per year.', '$5,000\n$100,000/yr'],
  ['Salary: $80–100k per year', '$80,000–$100,000/yr'],
  ['Pay: $20/hr - $30/hr', '$20–$30/hr'],
  ['Pay: $40 per hour - $50/hr', '$40–$50/hr'],
  ['Pay: $20/hr - $50,000 per year', '$20/hr–$50,000/yr'],
  ['Pay: $900–1k per week', '$900–$1,000/wk'],
  ['年収 800〜1,200万円', '¥8,000,000–¥12,000,000/yr'],
  ['Salary: $900–1,000k per year', '$900,000–$1,000,000/yr'],
  ['Pay: $20/hr or $50,000/yr', '$20/hr\n$50,000/yr'],
  ['Annual salary: $80,000 in California; $95,000 in New York.', '$80,000/yr\n$95,000'],
  ['Annual Compensation Range\n\n$80,000–$105,000', '$80,000–$105,000/yr'],
  // Layouts from real listings.
  ['Base salary: 100,000 USD – 166,750 USD for Level 1; and 116,000 USD – 189,750 USD for Level 2.', '$100,000–$166,750\n$116,000–$189,750'],
  ['US$ 96,000 – US$ 107,000', '$96,000–$107,000'],
  ['The expected base pay range is between $153,000 and $176,000.', '$153,000–$176,000'],
  ['$125,000 - $250,000 a year', '$125,000–$250,000/yr'],
  ['$90K – $115K • Offers Equity\nFounded in 2017 and valued at $15 billion.', '$90,000–$115,000'],
  ['The base range is $150,000 - $170,0000.', '$150,000–$170,0000'],
  ['Annual Salary USD 75,700 - 143,900 in Colorado // 81,700 - 155,500 in Massachusetts', '$75,700–$143,900/yr\n$81,700–$155,500'],
  // Other countries' currencies and number styles.
  ['Salary: $80,000 - $100,000 CAD per year', 'CA$80,000–CA$100,000/yr'],
  ['Salary: CAD $80,000 - $100,000', 'CA$80,000–CA$100,000'],
  ['Salary: AU$90k–AU$110k p.a.', 'A$90,000–A$110,000/yr'],
  ['Pay: S$5,000 to S$7,000 per month', 'S$5,000–S$7,000/mo'],
  ['Jahresgehalt: 55.000 – 70.000 €', '€55,000–€70,000/yr'],
  ['Gehalt: 4.500,50 EUR pro Monat', '€4,500.50/mo'],
  ['Salaire: 45 000 € à 55 000 € par an', '€45,000–€55,000/yr'],
  ["Salary: CHF 95'000 - 115'000 per year", 'CHF 95,000–CHF 115,000/yr'],
  ['CTC: ₹12,00,000 – ₹18,00,000', '₹12,00,000–₹18,00,000/yr'],
  ['Salary: 12-18 LPA', '₹12,00,000–₹18,00,000/yr'],
  ['Salary: ₹8 lakhs per annum', '₹8,00,000/yr'],
  ['年収 500万円〜800万円', '¥5,000,000–¥8,000,000/yr'],
  ['Salary: 25k-40k RMB per month', 'CN¥25,000–CN¥40,000/mo'],
  ['Salary: SEK 45 000 – 55 000 per month', 'SEK 45,000–SEK 55,000/mo'],
  ['Salary: 15 000 – 20 000 PLN monthly', 'PLN 15,000–PLN 20,000/mo'],
  ['Salary: R$ 8.000 - R$ 12.000 a month', 'R$8,000–R$12,000/mo'],
  ['Salary: RM 5,000 - RM 7,000 per month', 'MYR 5,000–MYR 7,000/mo'],
  ['Salary: AED 15,000–20,000 per month', 'AED 15,000–AED 20,000/mo'],
  ['Salary: KRW 60,000,000 - 80,000,000 annually', '₩60,000,000–₩80,000,000/yr'],
  ['', ''],
];
for (const [source, expected] of salaries) assert.equal(compensationLabel(source), expected, source);

assert.deepEqual(descriptionItems('First paragraph. Another sentence.\n\nSecond paragraph.\r\n• Third item\n- Fourth item\n1. Fifth item'),
  ['First paragraph. Another sentence.', 'Second paragraph.', 'Third item', 'Fourth item', 'Fifth item']);
assert.deepEqual(descriptionItems('•No space\n\n  \n·\u00a0\u00a0Copied Word bullet\n-5 degrees\n<img src=x onerror=alert(1)>'),
  ['No space', 'Copied Word bullet', '-5 degrees', '<img src=x onerror=alert(1)>']);
assert.deepEqual(descriptionItems(), []);
console.log(`${salaries.length} compensation and 3 paragraph-format checks passed.`);

/**
 * Every currency a business can pick: its ISO 4217 code, its English name and the sign people
 * write before an amount (owner, 2026-12-22: "currency symbols, short form and long name -
 * everywhere"). The codes are exactly the API's (mos.core.money.KNOWN_CURRENCIES), checked by
 * apps/web/test/currency-picker.test.ts, so nothing offered here is refused when saved.
 * Names are from the Unicode CLDR (Intl.DisplayNames "en"); signs are CLDR's English sign or,
 * where English has none, the sign written in that country (د.إ for the dirham). A currency
 * with no sign of its own shows its code. Static so the server and the browser draw the same.
 */
export type Currency = { code: string; name: string; symbol: string };

const ROWS: readonly (readonly [string, string, string])[] = [
  ["AED", "United Arab Emirates Dirham", "د.إ"],
  ["AFN", "Afghan Afghani", "؋"],
  ["ALL", "Albanian Lek", ""],
  ["AMD", "Armenian Dram", "֏"],
  ["ANG", "Netherlands Antillean Guilder", ""],
  ["AOA", "Angolan Kwanza", "Kz"],
  ["ARS", "Argentine Peso", "$"],
  ["AUD", "Australian Dollar", "A$"],
  ["AWG", "Aruban Florin", ""],
  ["AZN", "Azerbaijani Manat", "₼"],
  ["BAM", "Bosnia-Herzegovina Convertible Mark", "KM"],
  ["BBD", "Barbadian Dollar", "$"],
  ["BDT", "Bangladeshi Taka", "৳"],
  ["BGN", "Bulgarian Lev", ""],
  ["BHD", "Bahraini Dinar", "د.ب"],
  ["BIF", "Burundian Franc", ""],
  ["BMD", "Bermudan Dollar", "$"],
  ["BND", "Brunei Dollar", "$"],
  ["BOB", "Bolivian Boliviano", "Bs"],
  ["BRL", "Brazilian Real", "R$"],
  ["BSD", "Bahamian Dollar", "$"],
  ["BTN", "Bhutanese Ngultrum", "Nu."],
  ["BWP", "Botswanan Pula", "P"],
  ["BYN", "Belarusian Ruble", ""],
  ["BZD", "Belize Dollar", "$"],
  ["CAD", "Canadian Dollar", "CA$"],
  ["CDF", "Congolese Franc", ""],
  ["CHF", "Swiss Franc", "Fr."],
  ["CLP", "Chilean Peso", "$"],
  ["CNY", "Chinese Yuan", "CN¥"],
  ["COP", "Colombian Peso", "$"],
  ["CRC", "Costa Rican Colón", "₡"],
  ["CUP", "Cuban Peso", "$"],
  ["CVE", "Cape Verdean Escudo", ""],
  ["CZK", "Czech Koruna", "Kč"],
  ["DJF", "Djiboutian Franc", ""],
  ["DKK", "Danish Krone", "kr"],
  ["DOP", "Dominican Peso", "$"],
  ["DZD", "Algerian Dinar", "د.ج"],
  ["EGP", "Egyptian Pound", "E£"],
  ["ERN", "Eritrean Nakfa", ""],
  ["ETB", "Ethiopian Birr", "Br"],
  ["EUR", "Euro", "€"],
  ["FJD", "Fijian Dollar", "$"],
  ["FKP", "Falkland Islands Pound", "£"],
  ["GBP", "British Pound", "£"],
  ["GEL", "Georgian Lari", "₾"],
  ["GHS", "Ghanaian Cedi", "GH₵"],
  ["GIP", "Gibraltar Pound", "£"],
  ["GMD", "Gambian Dalasi", ""],
  ["GNF", "Guinean Franc", "FG"],
  ["GTQ", "Guatemalan Quetzal", "Q"],
  ["GYD", "Guyanaese Dollar", "$"],
  ["HKD", "Hong Kong Dollar", "HK$"],
  ["HNL", "Honduran Lempira", "L"],
  ["HTG", "Haitian Gourde", ""],
  ["HUF", "Hungarian Forint", "Ft"],
  ["IDR", "Indonesian Rupiah", "Rp"],
  ["ILS", "Israeli New Shekel", "₪"],
  ["INR", "Indian Rupee", "₹"],
  ["IQD", "Iraqi Dinar", "ع.د"],
  ["IRR", "Iranian Rial", ""],
  ["ISK", "Icelandic Króna", "kr"],
  ["JMD", "Jamaican Dollar", "$"],
  ["JOD", "Jordanian Dinar", "د.ا"],
  ["JPY", "Japanese Yen", "¥"],
  ["KES", "Kenyan Shilling", "KSh"],
  ["KGS", "Kyrgyz Som", "⃀"],
  ["KHR", "Cambodian Riel", "៛"],
  ["KMF", "Comorian Franc", "CF"],
  ["KPW", "North Korean Won", "₩"],
  ["KRW", "South Korean Won", "₩"],
  ["KWD", "Kuwaiti Dinar", "د.ك"],
  ["KYD", "Cayman Islands Dollar", "$"],
  ["KZT", "Kazakhstani Tenge", "₸"],
  ["LAK", "Laotian Kip", "₭"],
  ["LBP", "Lebanese Pound", "L£"],
  ["LKR", "Sri Lankan Rupee", "Rs"],
  ["LRD", "Liberian Dollar", "$"],
  ["LSL", "Lesotho Loti", ""],
  ["LYD", "Libyan Dinar", "ل.د"],
  ["MAD", "Moroccan Dirham", "د.م."],
  ["MDL", "Moldovan Leu", ""],
  ["MGA", "Malagasy Ariary", "Ar"],
  ["MKD", "Macedonian Denar", ""],
  ["MMK", "Myanmar Kyat", "K"],
  ["MNT", "Mongolian Tugrik", "₮"],
  ["MOP", "Macanese Pataca", ""],
  ["MRU", "Mauritanian Ouguiya", ""],
  ["MUR", "Mauritian Rupee", "Rs"],
  ["MVR", "Maldivian Rufiyaa", "Rf"],
  ["MWK", "Malawian Kwacha", ""],
  ["MXN", "Mexican Peso", "MX$"],
  ["MYR", "Malaysian Ringgit", "RM"],
  ["MZN", "Mozambican Metical", ""],
  ["NAD", "Namibian Dollar", "$"],
  ["NGN", "Nigerian Naira", "₦"],
  ["NIO", "Nicaraguan Córdoba", "C$"],
  ["NOK", "Norwegian Krone", "kr"],
  ["NPR", "Nepalese Rupee", "रु"],
  ["NZD", "New Zealand Dollar", "NZ$"],
  ["OMR", "Omani Rial", "ر.ع."],
  ["PAB", "Panamanian Balboa", ""],
  ["PEN", "Peruvian Sol", "S/"],
  ["PGK", "Papua New Guinean Kina", ""],
  ["PHP", "Philippine Peso", "₱"],
  ["PKR", "Pakistani Rupee", "Rs"],
  ["PLN", "Polish Zloty", "zł"],
  ["PYG", "Paraguayan Guarani", "₲"],
  ["QAR", "Qatari Riyal", "ر.ق"],
  ["RON", "Romanian Leu", "lei"],
  ["RSD", "Serbian Dinar", ""],
  ["RUB", "Russian Ruble", "₽"],
  ["RWF", "Rwandan Franc", "RF"],
  ["SAR", "Saudi Riyal", "ر.س"],
  ["SBD", "Solomon Islands Dollar", "$"],
  ["SCR", "Seychellois Rupee", ""],
  ["SDG", "Sudanese Pound", ""],
  ["SEK", "Swedish Krona", "kr"],
  ["SGD", "Singapore Dollar", "S$"],
  ["SHP", "St. Helena Pound", "£"],
  ["SLE", "Sierra Leonean Leone", ""],
  ["SOS", "Somali Shilling", ""],
  ["SRD", "Surinamese Dollar", "$"],
  ["SSP", "South Sudanese Pound", "£"],
  ["STN", "São Tomé & Príncipe Dobra", "Db"],
  ["SVC", "Salvadoran Colón", ""],
  ["SYP", "Syrian Pound", "£"],
  ["SZL", "Swazi Lilangeni", ""],
  ["THB", "Thai Baht", "฿"],
  ["TJS", "Tajikistani Somoni", ""],
  ["TMT", "Turkmenistani Manat", ""],
  ["TND", "Tunisian Dinar", "د.ت"],
  ["TOP", "Tongan Paʻanga", "T$"],
  ["TRY", "Turkish Lira", "₺"],
  ["TTD", "Trinidad & Tobago Dollar", "$"],
  ["TWD", "New Taiwan Dollar", "NT$"],
  ["TZS", "Tanzanian Shilling", "TSh"],
  ["UAH", "Ukrainian Hryvnia", "₴"],
  ["UGX", "Ugandan Shilling", "USh"],
  ["USD", "US Dollar", "$"],
  ["UYU", "Uruguayan Peso", "$"],
  ["UZS", "Uzbekistani Som", ""],
  ["VES", "Venezuelan Bolívar", ""],
  ["VND", "Vietnamese Dong", "₫"],
  ["VUV", "Vanuatu Vatu", ""],
  ["WST", "Samoan Tala", ""],
  ["XAF", "Central African CFA Franc", "FCFA"],
  ["XCD", "East Caribbean Dollar", "EC$"],
  ["XOF", "West African CFA Franc", "F CFA"],
  ["XPF", "CFP Franc", "CFPF"],
  ["YER", "Yemeni Rial", "ر.ي"],
  ["ZAR", "South African Rand", "R"],
  ["ZMW", "Zambian Kwacha", "ZK"],
  ["ZWG", "Zimbabwean Gold", ""],
];

export const CURRENCY_LIST: readonly Currency[] = ROWS.map(([code, name, symbol]) => ({ code, name, symbol }));

const BY_CODE = new Map(CURRENCY_LIST.map((c) => [c.code, c]));

/** Shown first: where this app's businesses sell most (India, the Gulf, then the big ones). */
export const POPULAR_CURRENCIES: readonly string[] = [
  "INR", "AED", "SAR", "QAR", "OMR", "KWD", "BHD", "USD", "EUR", "GBP", "SGD", "AUD", "CAD",
];

/** Other words people type for a currency: its country, slang, the plural. */
const ALIASES: Record<string, string> = {
  INR: "india rupees rs",
  AED: "uae dubai abu dhabi emirates dhs",
  SAR: "ksa saudi arabia riyadh",
  QAR: "qatar doha",
  OMR: "oman muscat",
  KWD: "kuwait",
  BHD: "bahrain",
  USD: "united states america usa us dollars",
  EUR: "europe eurozone germany france",
  GBP: "uk united kingdom england sterling quid",
  SGD: "singapore",
  AUD: "australia",
  CAD: "canada",
  JPY: "japan",
  CNY: "china rmb renminbi",
  NPR: "nepal",
  LKR: "sri lanka",
  BDT: "bangladesh",
  PKR: "pakistan",
  MVR: "maldives",
  THB: "thailand",
  MYR: "malaysia",
  CHF: "switzerland",
  HKD: "hong kong",
};

/** The currency for a code, or a bare entry for a code this list does not hold. */
export function currencyInfo(code: string): Currency {
  const upper = code.trim().toUpperCase();
  return BY_CODE.get(upper) ?? { code: upper, name: upper, symbol: "" };
}

/** "₹ INR · Indian Rupee"; a currency with no sign of its own: "CHF · Swiss Franc". */
export function currencyLabel(code: string): string {
  const c = currencyInfo(code);
  const head = c.symbol && c.symbol !== c.code ? `${c.symbol} ${c.code}` : c.code;
  return c.name === c.code ? head : `${head} · ${c.name}`;
}

const fold = (s: string) => s.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase().trim();

/**
 * The currencies matching what was typed (a sign, a code or a name, any case), best first:
 * the exact code, then the sign (any sign holding a typed $ or £ counts), then a code that starts with it, then a word of the
 * name or of its other words that starts with it, then anything that contains it. Empty
 * gives the whole list, popular ones first.
 */
export function searchCurrencies(query: string, list: readonly Currency[] = CURRENCY_LIST): Currency[] {
  const q = fold(query);
  if (!q) {
    const popular = POPULAR_CURRENCIES.map((c) => list.find((x) => x.code === c)).filter((c): c is Currency => Boolean(c));
    const rest = list.filter((c) => !POPULAR_CURRENCIES.includes(c.code)).sort((a, b) => a.name.localeCompare(b.name));
    return [...popular, ...rest];
  }
  const scored: [number, Currency][] = [];
  for (const c of list) {
    const code = c.code.toLowerCase();
    const symbol = fold(c.symbol);
    const words = fold(`${c.name} ${ALIASES[c.code] ?? ""}`);
    let score = -1;
    if (code === q) score = 0;
    else if (symbol && (symbol === q || (!/\p{L}/u.test(q) && symbol.includes(q)))) score = 1;
    else if (code.startsWith(q)) score = 2;
    else if (words.split(/[\s().,&-]+/).some((w) => w.startsWith(q)) || words.startsWith(q)) score = 3;
    else if (words.includes(q) || (symbol && symbol.includes(q))) score = 4;
    if (score >= 0) scored.push([score, c]);
  }
  const rank = (c: Currency) => {
    const i = POPULAR_CURRENCIES.indexOf(c.code);
    return i < 0 ? POPULAR_CURRENCIES.length : i;
  };
  return scored
    .sort((a, b) => a[0] - b[0] || rank(a[1]) - rank(b[1]) || a[1].name.localeCompare(b[1].name))
    .map(([, c]) => c);
}

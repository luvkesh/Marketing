# Tracked UPI payment links (`mos.paylinks`)

Backlog EP.1 to EP.3. A brand names the UPI ID it is paid on and makes a link for each
offer, post, message or printed poster. Each link has its own code, a page to share and a
UPI QR code to print. Nothing here calls a payment provider: the UPI address is built in
code and the QR image is made in process (`segno`).

## What was read (2026-12-19)

- **NPCI, UPI Linking Specifications, version 1.6 (November 2017, marked draft)**, read
  from a public copy: https://www.labnol.org/files/linking.pdf (NPCI does not publish it at
  an address we could open from here; check it against the copy your bank or payment
  provider gives you before relying on a detail not listed below).
  - Address: `upi://pay?name=value&...`; spaces are written `%20`.
  - `pa` payee UPI ID and `pn` payee name are mandatory. `am` is the amount as a decimal;
    "If 'am' is not present then field is editable". `cu`: only `INR`. `tn`: a short note.
    `tr`: the transaction reference, mandatory for merchant transactions.
  - `sign` (a signature made with the payee's key at their bank or provider), `mode` and
    `orgid` are listed as mandatory. We cannot sign, so we send none of the three; the
    specification says an app then warns that the source could not be verified. Static
    UPI QR codes in shops work the same way.
- **Razorpay, "Create a UPI Payment Link"**:
  https://razorpay.com/docs/api/payments/payment-links/create-upi.md. Read for EP.4 only
  (a provider that confirms payments by itself); nothing is built against it. India only,
  INR only, live keys only (no test mode for UPI links), no partial payments, minimum 100
  paise, `reference_id` at most 40 characters and unique per link.

## What we write, and what we do not know

- `tn` always starts with the link's code, so the payer's and the payee's records of the
  payment carry it. `tr` carries the code only when the owner says the UPI ID is a
  business (merchant) one.
- We do not know a payment happened. A UPI app tells the payer and the payee's bank, not
  us. Payments are counted when a person records them against the link (EP.2) or, later,
  when a provider confirms them (EP.4). Until then a link shows page opens only, and its
  money is `unavailable`, never zero.
- UPI apps and banks set their own limits and may refuse an address with a fixed amount to
  a personal UPI ID. We do not guess those limits.

## Payments (EP.1 task P.1.2)

- A person with `data.manage` records a payment against a link: amount, time and the
  bank's reference number (UTR). The reference is unique per brand, so the same payment
  entered twice is refused (409 `reference_taken`).
- Each payment is a first-party order (`customer_order`, source `paylink`, external id
  `paylink:<code>:<reference>`) with one touchpoint: source = the link's placement, medium
  `payment_link`, campaign = the link's campaign, content = the link's code. Sales,
  attribution and the Money page count it as they count every order. The payment-link
  totals are a view of the same orders: never add them to Sales.
- A mistake is undone with a reason: the order gets a full refund with the id `undone`,
  which marks it as never a sale. `mos.commerce.models.counted()` leaves such an order out
  of orders, sales, refunds, customers, attribution, lead scores and timelines (w1-2), and
  the payment leaves the link's total. A person may then record the same reference again
  with the right amount and time: the payment counts again with a new order (external id
  `paylink:<code>:<reference>:<suffix>`); the first order stays undone and the audit
  event keeps what was replaced. A Razorpay event never counts an undone reference again.
- A payment more than a day before the link was made is refused (`before_link`): it did
  not come by this link.
- The payer's email address or phone number may be given; the order then names the
  customer, so it shows on their contact page and counts as a customer.
- A link's money is `unavailable` until it has a counted payment.

## Payments Razorpay reports (EP.1 task P.1.4, part 1)

`provider.py`. Each business uses its own Razorpay account; we hold none of its API keys
and call nothing. The owner makes a webhook secret here (shown once; we keep it sealed and
a replaced one works for a day), adds the brand's webhook address
(`<pay page>/hooks/razorpay/<token>`; the web app passes the bytes to
`POST /api/v1/pay/hooks/razorpay/{token}` unchanged) with the event `qr_code.credited`,
and enters a link's Razorpay QR code id on the link. An event counts only when its
signature over the raw body matches, it is new by its event id, the payment is captured
and in rupees, and a link of that brand has the QR code. It is then a payment like any
other (source `razorpay`), by the bank's reference (`rrn`) when Razorpay gives one, so the
same payment entered by hand is not counted twice. The payer's `email` and `contact`, when
the event has them, name the order's customer. The token in the address only names the
brand; the signature is the proof. Docs facts: `mos/connectors/razorpay/README.md`.

## Tracked links and the link page (EP.1 task P.1.5)

`links.py`. A tracked link leads to a page on the business's own website. Its public
address (`<pay page>/go/<token>`) counts one click for the day and sends the visitor on
with our UTM values: `utm_source` is where the link is used, `utm_medium` is `link`,
`utm_campaign` is `mos-<campaign id>` when it has a campaign and `utm_content` is the
link's code. UTM values the address already had are replaced; its other values stay. Only
an HTTPS address with a public host name is accepted, and a link is never edited, so an
address that was shared cannot be pointed somewhere else later. The brand's link page
(`<pay page>/links/<token>`) shows up to 12 active links the team chose, oldest first, for
an Instagram bio. Clicks count every request for the address, link previews included, and
the screens say so: it is a ceiling, not a count of people. Nothing about a visitor is
stored.

`short.py` (ADR-028): every new tracked link, link page and payment link also gets a
short address `<site>/l/<code>`, which is what the app shows and what a page QR code
holds. The long signed addresses keep working for good.

## Rules

- Only owners (`payments.manage`) set or change the UPI ID, and only just after using a
  second factor (MFA step-up), because a changed UPI ID redirects money. Every change is
  audited with the old and the new UPI ID.
- A link's terms never change after it is made: a printed QR code cannot. Archive it and
  make another.
- The share page (`<MOS_PAYMENT_PAGE_URL>/<token>`) always pays the brand's current UPI ID.
  A printed UPI QR code holds the UPI ID it was made with; `payee_current` is false on
  links made before the last change so their posters can be reprinted.
- The page token is signed (`Settings.payment_link_token_key`) and names the organization
  and the link. It never expires, because posters are scanned for years.
- Opens are counted per link and day from the page's own script. Nothing about the visitor
  is stored.

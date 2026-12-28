# Team Megaphone (`mos.advocacy`)

Staff share the business's approved posts from their own accounts, by their own choice, and the
business sees who brought in clicks. Owner's ask: "All 10 are good" (2026-12-28), idea 6 of the
second feature list ("staff share approved posts from their own accounts").

## How it works

1. Someone with `planning.write` offers an **approved** post (a `channel_adaptation` with status
   `approved`) to the team: a `share_pack` with suggested words (the post's own words by default)
   and the business's own page the links lead to (HTTPS, checked as tracked links are).
2. Each member decides for themselves whether to take part (`share_member`, joined or left). Nobody
   can join for someone else. Leaving stops new links; links already shared keep working.
3. A member who joined takes their own link per post (`share_link` → a `tracked_link` with
   placement `staff`, short address `/l/<code>`). Clicks are counted by the tracked-link follow
   route; UTM values are `utm_source=staff`, `utm_medium=link`, `utm_content=<code>`, so orders
   reported with them are attributed like any touchpoint.
4. The person's browser opens the platform's own share screen with their words and link, or
   copies the words and opens the site. They post it, change it, or close it. We count the press
   (`share_tap_day`), never a post: we do not learn whether one went out.
5. Analytics readers see "who brought in clicks": only people who took a link appear, so not
   taking part is never shown.

No connector, no credentials and no Action Gateway action: nothing leaves the product on the
person's behalf (ADR-041). Staff links are kept off the brand's Links & bio page list.

## What each platform allows for sharing to a personal account (docs read 2026-12-28)

| Platform | What we use | Source |
| --- | --- | --- |
| WhatsApp | `https://wa.me/?text=<words and link>`: the person picks a chat | [WhatsApp FAQ: click to chat](https://whatsapp.com/faq/en/general/26000030) |
| X | `https://x.com/intent/tweet?text=&url=` (text editable, 280 characters with the link) | [X web intent](https://docs.x.com/x-for-websites/post-button/guides/web-intent) |
| Threads | `https://www.threads.com/intent/post?text=&url=` | [Threads web intents](https://developers.facebook.com/docs/threads/threads-web-intents) |
| Telegram | `https://t.me/share/url?url=&text=` | [Telegram sharing button](https://core.telegram.org/widgets/share) |
| Bluesky | `https://bsky.app/intent/compose?text=` (300 graphemes) | [Bluesky action intent links](https://www.docs.bsky.app/docs/advanced-guides/intent-links) |
| Facebook | Copy the words, open facebook.com. The documented Share Dialog (`/dialog/share?app_id=&href=`) needs our app id and takes no words; Meta's policy is not to prefill content the person did not write. | [Share Dialog](https://developers.facebook.com/docs/sharing/reference/share-dialog), [Developer Policies](https://developers.facebook.com/devpolicy) |
| LinkedIn | Copy the words, open linkedin.com/feed. LinkedIn's docs describe only the JS Share Plugin (`data-url`), no address that takes words. | [Share Plugin](https://learn.microsoft.com/en-us/linkedin/consumer/integrations/self-serve/plugins/share-plugin) |
| Instagram | Copy the words, save the picture, open instagram.com. The Content Publishing API works only for professional accounts, and there is no share address; links in captions are not clickable. | [Content Publishing](https://developers.facebook.com/docs/instagram-platform/content-publishing/) |
| Phone | The browser's share sheet (`navigator.share`), where it exists | Web Share API |

Rules kept: no rewards for shares (Meta Developer Policies 2.7 forbid programs that exchange
shares), and a default "(I work at <brand>.)" line the person can untick, since posting about
one's employer is a material connection (ASCI and FTC endorsement rules).

## Not done

- Facebook's Share Dialog with our Meta app id (would share the link card, still no words).
- Notifying staff of a new post (email or WhatsApp would go through the Action Gateway, with the
  person's consent).
- Orders per person on screen (orders carry `utm_content`; the Sales page already counts them by
  source `staff`).

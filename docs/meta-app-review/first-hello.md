# Meta App Review pack: First Hello (Instagram and Facebook comments and private messages)

Prepared 2026-12-29 for the owner. Nothing here was submitted, and no Meta setting was changed:
the owner does every step in the Meta app dashboard. Facts were read from Meta's documentation
on 2026-12-29:

- [Permissions reference](https://developers.facebook.com/docs/permissions)
- [Instagram messaging App Review: apps for other businesses](https://developers.facebook.com/documentation/business-messaging/instagram-messaging/app-review/apps-for-other-businesses)
- [Webhooks getting started](https://developers.facebook.com/docs/graph-api/webhooks/getting-started), [Instagram webhooks](https://developers.facebook.com/docs/instagram-platform/webhooks), [Messenger webhooks](https://developers.facebook.com/docs/messenger-platform/webhooks)

AutoGrow X serves other businesses, so this follows Meta's "apps for other businesses" path:
each permission gets Advanced Access through App Review, with a written use and a screencast.
Business verification of the company that owns the Meta app is also needed. The reviewers use
their own accounts and need no role on the app. Never give them personal or test-user logins.

## 1. Before you submit (owner, in the Meta app dashboard)

1. Business verification for the company that owns the app.
2. App type Business, using Facebook Login for Business. If `META_LOGIN_CONFIG_ID` is set, add
   every permission below to that configuration, because the configuration replaces the list
   of permissions.
3. Webhooks: add the callback URL `https://<your domain>/api/v1/hooks/meta`. The Verify token
   is the value you put in the `staging-infra` secret `META_WEBHOOK_VERIFY_TOKEN` (then run
   **Apply staging infrastructure**). Subscribe these fields:
   - Instagram: `comments` and `messages`.
   - Page: `feed` and `messages`.
4. Switch the app to Live mode once review passes. Instagram messaging webhooks reach only
   people with a role on the app until the app is published.
5. Accounts connected before the new permissions were granted must sign in again on
   Connected accounts.

## 2. Permissions to ask for, and what to write

| Permission | Why First Hello needs it (paste as the use description) |
| --- | --- |
| `instagram_basic` | Shows the business's Instagram account (name, id) on Connected accounts and links comments and messages to it. |
| `instagram_manage_comments` | Reads comments on the business's own Instagram posts into its Inbox, and posts the business's replies, which a teammate writes or which the business's AI assistant drafts within the limits the business set. Every reply goes through our approval and permission checks. |
| `instagram_manage_messages` | Reads the business's Instagram Direct messages into its Inbox (a custom inbox with a full chat view), and sends the business's replies inside Meta's 24-hour window. Automated replies always start by saying an automated assistant is answering, and anyone who asks for a person gets one. When a customer unsends a message, our copy of it is deleted. |
| `pages_show_list` | Lets the person pick which of their Pages (and the Instagram accounts linked to them) to connect. |
| `pages_read_engagement` | Reads the Page's own posts so comments can be shown next to the post they were left on. |
| `pages_read_user_content` | Reads comments people leave on the Page's posts into the Inbox. |
| `pages_manage_engagement` | Posts the business's replies to comments on its Page posts. |
| `pages_messaging` | Reads Messenger conversations with the Page and sends the business's replies inside the 24-hour window (customer support, answering questions about the business's products). |
| `pages_manage_metadata` | Subscribes the business's Page to our webhooks, so new comments and messages arrive within seconds instead of at the next two-minute read. |
| `business_management` | Needed alongside `pages_messaging`, `pages_show_list` and `instagram_manage_messages` for business-owned Pages. The sign-in screen tells the admin they are giving the app permission to manage these business assets. |
| Human Agent feature (optional) | A teammate in the business sometimes needs more than 24 hours to answer a customer who was handed over to a person, for example a refund or a complaint that must be checked with another team. With Human Agent, only a person's reply (never an automated one) is sent with the HUMAN_AGENT tag, up to 7 days after the customer's last message. |

Already asked for publishing (separate pack, PR 592): `pages_manage_posts`,
`instagram_content_publish`, `instagram_manage_contents`.

## 3. The screencast (one recording covers every permission)

Record on the live site with a real Page and Instagram professional account that you own.
Use the same app you submit. Show each step slowly, with English captions.

1. Sign in to AutoGrow X, open **Connected accounts** and press **Connect** on Facebook Pages,
   then Instagram. Show the Facebook Login for Business screens: choose the Page and the
   Instagram account and grant every permission, including the screen about managing business
   assets.
2. From a second, personal account, comment on one of the Page's posts and on one Instagram
   post. Show both arriving in **Inbox** under **Comments**, and the Instagram / Facebook
   filter.
3. Reply to the Instagram comment from the Inbox. Show the reply on Instagram.
4. **Starting a conversation**: from the personal account, send the Instagram account a direct
   message, "Do you run trips in March?". Show it arriving under **Private messages**, then
   open the chat view.
5. **Automated experience within 30 seconds**: with First Hello's Instagram private-message
   switch on (Comments & messages, First Hello card), the AI answers. Show on the phone that
   the answer starts with "Hi, <assistant name> here, <brand>'s automated assistant." and that
   it arrived within 30 seconds.
6. **Hand over to a person**: send "I want a refund, please let me talk to a person". Show the
   short personal holding message, the chat marked as waiting for a person in the Inbox, and a
   teammate pressing **Take over this chat** and replying. Show that no automated reply
   follows until **Hand back to First Hello** is pressed.
7. **Unsent messages**: from the personal account, unsend a message. Show it gone from the chat
   view ("The customer unsent this message").
8. **Custom inbox actions**: send, reply, and show the message list per chat. Repeat steps
   4 to 6 in Messenger with the Page.
9. Human Agent (only if asked for): open a chat whose customer wrote more than 24 hours ago.
   Show that only a teammate can reply ("Only a teammate can answer now, until …") and the
   reply arriving.

Verification details: platform **Website**, with the URL of the sign-in page. The steps are
the ones above. Reviewers sign in with Facebook Login for Business, so no test login is
needed.

## 4. Owner test list (practice accounts, before you record)

Run these on the practice Instagram and Facebook accounts (badged **Practice data**). Each
line says what you should see.

1. Connect the practice Instagram account. Comments and private messages appear in the Inbox
   **once each**, under the right toggle (Comments or Private messages), and the
   Instagram / Facebook filter shows only that platform's items.
2. Older history (up to 30 days) is shown but never answered automatically.
3. On the First Hello card, each of the four switches works alone. For example, Instagram
   private messages on with Facebook private messages off answers only Instagram chats.
   Turning a switch off fails First Hello's replies on that platform that have not gone yet
   ("First Hello was turned off before it was sent").
4. A simple question ("Do you run trips to Spiti?") gets an answer that starts with the
   automated-assistant line and your assistant's name.
5. "I want a refund" or "let me talk to a person" goes to a person. At AI level 4 or higher,
   one short holding message goes, never two for the same wait, and the chat shows **Holding
   message**.
6. Take over a chat, then send another message as the customer. No automated reply goes until
   you press **Hand back**. Replying yourself also takes the chat over.
7. A chat whose newest customer message is more than 24 hours old gets no automated reply,
   and after 7 days nobody can reply.
8. Pause (AI controls): automatic replies stop, but new comments and messages still arrive.

Until the AI's live check passes (it needs credit on the Anthropic account), the private-message
switches say "assistant not ready", so lines 3 to 6 wait for that.

## 5. Not built yet

- Subscribing each connected Page to the webhooks (`POST /{page-id}/subscribed_apps`). It
  changes the customer's Page, so it will be an Action Gateway action, and it needs
  `pages_manage_metadata`. Until then the two-minute reads bring new items in.
- Product answers in private messages (next), and per-customer export and erase.

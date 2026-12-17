# IndexNow client (`mos.connectors.indexnow`)

Backlog 6.9.4. Tells search engines that use IndexNow (Bing, Yandex, Naver, Seznam, Yep,
Amazon and others; not Google) about a new page at once. It is an HTTP client only, used by a
CMS connector's `website.indexnow_notify`, so a notification is always a gateway-approved
execution on the site's CMS account; nothing else calls it.

## Official documentation (read 2026-12-17)

- Protocol: https://www.indexnow.org/documentation
- FAQ (endpoints, sharing, how often): https://www.indexnow.org/faq
- For search engines (the shared list of participants): https://www.indexnow.org/searchengines

## What it does

- **Key**: 8 to 128 characters of `a-z`, `A-Z`, `0-9` and `-` (the page also says
  "hexadecimal"; the key we make, 32 hex characters, meets both). One key per site, made
  the first time a new page is notified (`site.indexnow_key`). It is public by design, so
  it is kept on the site row, not in the vault.
- **Key file**: option 1, a UTF-8 text file `/<key>.txt` at the host's root holding the
  key, put there by the CMS within the same execution. A brand zone over that path skips
  the notification. Option 2 (`keyLocation`) is not used.
- **Submission**: `POST https://api.indexnow.org/indexnow` ("IndexNow global" in the FAQ;
  "You may submit your request to only one of the following participating endpoints"; it
  is shared with the others), `Content-Type: application/json; charset=utf-8`, body
  `{host, key, urlList}`, at most 10,000 URLs, every one on the host.
- **Answers**: 200 received; 202 received, key validation pending (both verified: received
  is all IndexNow can say); 400 bad format, 403 key not valid, 422 URLs not on the host or
  key mismatch (failed, with the reason); 429 too many requests (`RateLimitedError`, 10
  minutes, the FAQ's troubleshooting wait); 5xx and network errors (`TransientError`).

## Limits and not done

- The FAQ asks not to send the same URL many times a day; each new page is notified once
  (key `site-change:<id>:indexnow`) and never retried after a failure.
- Updated and removed pages are not notified yet.
- Not run against the live endpoint: no real CMS connector exists yet. The CMS twins send
  through this client to a twin endpoint (`connectors/simulated/indexnow.py`).

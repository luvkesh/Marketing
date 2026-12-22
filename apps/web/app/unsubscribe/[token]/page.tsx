import { Card, InlineAlert } from "@mos/ui";
import type { Metadata } from "next";
import { headers } from "next/headers";

import { ActionForm } from "@/components/action-form";
import { negotiate, translator, type Locale } from "@/lib/i18n";
import { readLink, senderName } from "@/lib/unsubscribe";

import { confirmUnsubscribe } from "./actions";

export const dynamic = "force-dynamic";

/** People who open this page have no account here: their browser's languages choose it. */
async function locale(): Promise<Locale> {
  return negotiate((await headers()).get("accept-language"));
}

export async function generateMetadata(): Promise<Metadata> {
  const t = translator(await locale());
  return {
    title: t("unsubscribe.title"),
    robots: { index: false, follow: false },
    referrer: "no-referrer",
  };
}

function Frame({ lang, title, children }: { lang: Locale; title: string; children: React.ReactNode }) {
  return (
    <main lang={lang} className="mx-auto max-w-lg px-4 pt-24">
      <Card className="flex flex-col gap-4">
        <h1 className="text-lg font-semibold">{title}</h1>
        {children}
      </Card>
    </main>
  );
}

/**
 * Where the unsubscribe link in a campaign email leads. Opening it changes nothing, since
 * mail scanners open links too: the button does. Mail clients that offer their own
 * unsubscribe button post to ./one-click instead (RFC 8058). Localized (backlog 9.4.1).
 */
export default async function UnsubscribePage({ params }: { params: Promise<{ token: string }> }) {
  const { token } = await params;
  const lang = await locale();
  const t = translator(lang);
  const found = await readLink(token);
  if (!found) {
    return (
      <Frame lang={lang} title={t("unsubscribe.title")}>
        <InlineAlert tone="danger" title={t("unsubscribe.invalid.title")}>
          {t("unsubscribe.invalid.body")}
        </InlineAlert>
      </Frame>
    );
  }
  const values = { from: senderName(found) || t("unsubscribe.this_sender"), address: found.address };
  if (found.unsubscribed) {
    return (
      <Frame lang={lang} title={t("unsubscribe.done.title")}>
        <p className="text-sm">{t("unsubscribe.done.body", values)}</p>
      </Frame>
    );
  }
  return (
    <Frame lang={lang} title={t("unsubscribe.ask.title", values)}>
      <p className="text-sm">{t("unsubscribe.ask.body", values)}</p>
      <ActionForm
        action={confirmUnsubscribe.bind(null, token, lang)}
        submitLabel={t("unsubscribe.ask.submit")}
        pendingLabel={t("unsubscribe.ask.pending")}
      />
    </Frame>
  );
}

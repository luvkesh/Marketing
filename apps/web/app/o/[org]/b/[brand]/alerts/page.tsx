import {
  Badge,
  Card,
  Disclosure,
  EmptyState,
  InlineAlert,
  PageHeader,
} from "@mos/ui";
import { Bell } from "lucide-react";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { PageLinks } from "@/components/page-links";
import { offsetOf, pageHref, pageNumber, pageOf } from "@/lib/paging";
import { ALERT_KINDS, alertHref, alertsMessage } from "@/lib/alerts";
import { api, data } from "@/lib/api";

import { markAllRead, markRead } from "./actions";
import { brandTimeZone } from "@/lib/brand-time";
import { dateTime } from "@/lib/when";

/** Alerts on one page (speed hunt 3: "600 unread" showed 50, with no way to the others). */
const ALERTS_PER_PAGE = 50;

export default async function Alerts({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<{ done?: string | string[]; page?: string | string[] }>;
}) {
  const { org, brand } = await params;
  const query = await searchParams;
  const zone = await brandTimeZone(org, brand);
  const when = (iso: string) => dateTime(iso, zone);
  const done = alertsMessage(query.done);
  const page = pageNumber(query.page);
  const base = `/o/${org}/b/${brand}/alerts`;
  const client = await api(base);
  const view = await client
    .GET("/api/v1/orgs/{org_id}/alerts", {
      params: { path: { org_id: org }, query: { limit: ALERTS_PER_PAGE, offset: offsetOf(page, ALERTS_PER_PAGE) } },
    })
    .then((r) => data(r, base));
  const pages = pageOf(view.total, page, ALERTS_PER_PAGE, view.alerts.length, "Alerts");
  const pageLink = (n: number) => pageHref(base, {}, n);

  return (
    <>
      <PageHeader
        title="Alerts"
        description="What needs you right now. Only you see your alerts."
      />
      <div className="flex max-w-3xl flex-col gap-4">
        {done ? <InlineAlert tone="success" title={done} /> : null}
        <Card
          role="region"
          aria-label="Your alerts"
          className="flex flex-col gap-3"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="font-medium">
              {view.unread === 0 ? "Nothing unread" : `${view.unread} unread`}
            </h2>
            {view.unread > 0 ? (
              <ActionForm
                action={markAllRead.bind(null, org, brand)}
                submitLabel="Mark all as read"
                variant="secondary"
              />
            ) : null}
          </div>
          {view.alerts.length === 0 && page > 1 ? (
            <EmptyState icon={Bell} title="No more alerts">
              <Link className="text-accent hover:underline" href={pageLink(pages.previous ?? 1)}>
                Back to the last page
              </Link>
            </EmptyState>
          ) : view.alerts.length === 0 ? (
            <EmptyState icon={Bell} title="No alerts yet">
              You&apos;re all caught up. When something needs you, it shows here.
            </EmptyState>
          ) : (
            <ul className="flex flex-col divide-y divide-border">
              {view.alerts.map((a) => (
                <li
                  key={a.id}
                  aria-label={a.title}
                  className="flex flex-col gap-1 py-3 first:pt-0 last:pb-0"
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge tone={a.read_at ? "neutral" : "info"}>
                      {ALERT_KINDS[a.kind]}
                    </Badge>
                    <Link
                      className="font-medium underline"
                      href={alertHref(a.link_path, base)}
                    >
                      {a.title}
                    </Link>
                  </div>
                  {a.body ? <p className="text-[0.8125rem]">{a.body}</p> : null}
                  <div className="flex flex-wrap items-center gap-3 text-[0.8125rem] text-fg-muted">
                    <span>{when(a.created_at)}</span>
                    {a.read_at ? (
                      <span>Read</span>
                    ) : (
                      <ActionForm
                        action={markRead.bind(null, org, brand, a.id)}
                        submitLabel="Mark as read"
                        variant="secondary"
                      />
                    )}
                  </div>
                </li>
              ))}
            </ul>
          )}
          <PageLinks pages={pages} href={pageLink} label="More alerts" previousLabel="Newer alerts" nextLabel="Older alerts" />
        </Card>
        <Card
          role="region"
          aria-label="Phone app"
          className="flex flex-col gap-2"
        >
          <h2 className="font-medium">Use it on your phone</h2>
          <p className="text-[0.8125rem] text-fg-muted">
            Add this app to your phone&apos;s Home Screen to open it like any
            other app. Alerts on your phone itself come in a later update; until
            then they show on this page.
          </p>
          <Disclosure label="iPhone or iPad (iOS 17 or later)">
            <ol className="list-decimal pl-5 text-[0.8125rem]">
              <li>Open this page in Safari.</li>
              <li>Tap Share, then Add to Home Screen.</li>
              <li>Open the app from your Home Screen and sign in.</li>
            </ol>
            <p className="mt-2 text-[0.8125rem] text-fg-muted">
              Older iPhones (before iOS 17) are not supported.
            </p>
          </Disclosure>
          <Disclosure label="Android">
            <ol className="list-decimal pl-5 text-[0.8125rem]">
              <li>Open this page in Chrome.</li>
              <li>Tap the menu, then Add to Home screen or Install app.</li>
            </ol>
          </Disclosure>
        </Card>
      </div>
    </>
  );
}

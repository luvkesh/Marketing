"use client";

import { Button, EmptyState } from "@mos/ui";
import { usePathname } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";

import { DocumentTitle } from "@/components/document-title";

/** What lib/auth.ts `accessHelp` found (repeated here: that module is server-only). */
export type AccessHelpView =
  | { kind: "switch"; href: string; email: string }
  | { kind: "not_member"; email: string; href: string }
  | { kind: "brand_lost"; org: string }
  | null;

/** `{email}` filled in (the catalogues stay on the server). */
function fill(template: string, values: { email: string }): string {
  return template.replaceAll("{email}", values.email);
}

export interface AccessLabels {
  /** With `{email}`. */
  switchTitle: string;
  switchBody: string;
  switchOpen: string;
  lostTitle: string;
  lostBody: string;
  openBusiness: string;
  /** No account here is in the business (with `{email}`); without them the plain text shows. */
  otherTitle?: string;
  otherBody?: string;
  otherOpen?: string;
}

/**
 * A not-found page that says when the reason is the person's access (lib/auth.ts
 * `accessHelp`): another account signed in here is the business's member now (the page
 * moves on to it with a full load), or the brand was taken from them. The server's answer
 * comes in `initial`; it is asked again for the address shown, because a not-found page
 * reached by moving between pages of one brand is the one rendered with that brand's frame,
 * from before the access changed. Otherwise `children`, the plain not-found text.
 */
export function AccessCheck({
  initial,
  labels,
  frame,
  children,
}: {
  initial: AccessHelpView;
  labels: AccessLabels;
  /** brand: inside the app's frame; page: the bare not-found card. */
  frame: "brand" | "page";
  children: ReactNode;
}) {
  const pathname = usePathname();
  const [help, setHelp] = useState<AccessHelpView>(initial);
  useEffect(() => {
    const controller = new AbortController();
    const query = new URLSearchParams({ path: `${pathname}${window.location.search}` });
    fetch(`/auth/access?${query.toString()}`, { signal: controller.signal, cache: "no-store" })
      .then((r) => (r.ok ? (r.json() as Promise<{ help: AccessHelpView }>) : null))
      .then((body) => {
        if (body) setHelp(body.help);
      })
      .catch(() => undefined);
    return () => controller.abort();
  }, [pathname]);
  useEffect(() => {
    if (help?.kind === "switch") window.location.replace(help.href);
  }, [help]);
  if (!help) return <>{children}</>;
  if (help.kind === "not_member" && !(labels.otherTitle && labels.otherBody && labels.otherOpen)) return <>{children}</>;
  const title =
    help.kind === "switch"
      ? fill(labels.switchTitle, { email: help.email })
      : help.kind === "not_member"
        ? fill(labels.otherTitle ?? "", { email: help.email })
        : labels.lostTitle;
  const body =
    help.kind === "switch"
      ? fill(labels.switchBody, { email: help.email })
      : help.kind === "not_member"
        ? fill(labels.otherBody ?? "", { email: help.email })
        : labels.lostBody;
  // Full page loads: the frame around this page belongs to the account or brand left behind.
  const link =
    help.kind === "switch" ? (
      <a href={help.href}>{fill(labels.switchOpen, { email: help.email })}</a>
    ) : help.kind === "not_member" ? (
      <a href={help.href}>{fill(labels.otherOpen ?? "", { email: help.email })}</a>
    ) : (
      <a href={`/o/${encodeURIComponent(help.org)}`}>{labels.openBusiness}</a>
    );
  if (frame === "page") {
    return (
      <>
        <DocumentTitle title={title} />
        <EmptyState title={title}>
          <p>{body}</p>
          <Button asChild variant="secondary" className="mt-4">
            {link}
          </Button>
        </EmptyState>
      </>
    );
  }
  return (
    <>
      <DocumentTitle title={title} />
      <section className="mos-liquid mx-auto flex max-w-xl flex-col items-center rounded-[22px] px-6 py-10 text-center">
        <h1 className="text-lg font-semibold">{title}</h1>
        <p className="mt-1 text-sm text-fg-muted">{body}</p>
        <Button asChild variant="secondary" className="mt-4">
          {link}
        </Button>
      </section>
    </>
  );
}

import { Badge } from "@mos/ui";
import type { Metadata } from "next";
import Link from "next/link";
import type { ReactNode } from "react";

import { Art } from "@/components/art";
import { readAdminSession } from "@/lib/admin";

import { signOutAdmin } from "./actions";

export const metadata: Metadata = {
  title: "Platform admin",
  robots: { index: false, follow: false },
};

/** The operator's area: separate from every organization's pages, with its own sign-in. */
export default async function AdminLayout({ children }: { children: ReactNode }) {
  const session = await readAdminSession();
  return (
    <div className="min-h-screen">
      <header className="mos-bar sticky top-0 z-10 border-b border-border">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-x-4 gap-y-2 px-4 py-3">
          <div className="flex items-center gap-3">
            <Link href="/admin" className="inline-flex items-center gap-2 font-semibold">
              <Art name="shield-check" size={28} small eager />
              Super Grow OS admin
            </Link>
            <Badge tone="warning">Operator only</Badge>
          </div>
          {session ? (
            <form action={signOutAdmin} className="flex min-w-0 items-center gap-3 text-sm text-fg-muted">
              <span className="min-w-0 truncate">{session.email}</span>
              <button className="shrink-0 underline" type="submit">
                Sign out of admin
              </button>
            </form>
          ) : null}
        </div>
      </header>
      {children}
    </div>
  );
}

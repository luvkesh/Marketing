import { Badge } from "@mos/ui";
import type { Metadata } from "next";
import type { ReactNode } from "react";

import { readAdminSession } from "@/lib/admin";

import { signOutAdmin } from "./actions";

export const metadata: Metadata = {
  title: "Platform admin · AI Marketing & Growth OS",
  robots: { index: false, follow: false },
};

/** The operator's area: separate from every organization's pages, with its own sign-in. */
export default async function AdminLayout({ children }: { children: ReactNode }) {
  const session = await readAdminSession();
  return (
    <div className="min-h-screen">
      <header className="border-b border-border">
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-4 py-3">
          <div className="flex items-center gap-3">
            <span className="font-semibold">Platform admin</span>
            <Badge tone="warning">Operator only</Badge>
          </div>
          {session ? (
            <form action={signOutAdmin} className="flex items-center gap-3 text-sm text-fg-muted">
              <span>{session.email}</span>
              <button className="underline" type="submit">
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

import "server-only";

import type { Metadata } from "next";

import { localizeNav } from "./i18n/nav";
import { NAV, NAV_GROUPS } from "./nav";
import { recordTitle } from "./page-title";
import { preferences } from "./preferences-server";

/**
 * A detail page's metadata: its record's name before the section's, in the person's
 * language ("Monsoon hill stations · Ads · AutoGrow X" with the brand layout's template).
 */
export async function recordMetadata(name: string | null | undefined, segment: string): Promise<Metadata> {
  const { locale } = await preferences();
  const { items } = localizeNav(NAV, NAV_GROUPS, locale);
  return { title: recordTitle(name, segment, items) };
}

import "server-only";

import { api, data } from "@/lib/api";
import { brandTimeZone } from "@/lib/brand-time";
import { choicesOf } from "@/lib/video-maker";

/** What the plan form needs: the options, the brand's people and its licensed pictures and sounds. */
export async function planChoices(org: string, brand: string, here: string) {
  const client = await api(here);
  const path = { org_id: org, brand_id: brand };
  const [options, people, images, sounds, trending, timeZone] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/video-maker/options", { params: { path } }).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/presenters", { params: { path } }).then((r) => data(r)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/assets", {
        params: { path, query: { kind: "image", status: "active", limit: 100 } },
      })
      .then((r) => data(r)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/assets", {
        params: { path, query: { kind: "audio", status: "active", limit: 100 } },
      })
      .then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/video-maker/sounds", { params: { path } }).then((r) => data(r)),
    brandTimeZone(org, brand),
  ]);
  return {
    options,
    people,
    products: choicesOf(images, "image", timeZone),
    sounds: choicesOf(sounds, "audio", timeZone),
    trending,
  };
}

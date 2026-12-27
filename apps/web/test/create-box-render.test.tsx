import { renderToString } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ refresh: () => {}, replace: () => {}, push: () => {} }),
  useParams: () => ({}),
  usePathname: () => "/o/o1/b/b1/studio",
  useSearchParams: () => new URLSearchParams(),
}));

import { CreateBox } from "@/components/create-box";
import { InspirationDrop } from "@/components/inspiration-drop";
import type { BoxState } from "@/lib/create-box";

const none = async () => ({ ok: false as const, error: "x" });
const actions = {
  start: none,
  complete: async () => null,
  status: async () => "stored",
  kept: async () => null,
  owned: async () => null,
  make: async (): Promise<BoxState> => ({}),
  early: async (): Promise<BoxState> => ({}),
};
const video = {
  key: "video_best",
  kind: "video" as const,
  effort: "best" as const,
  label: "Best",
  models: ["Veo"],
  credits: 150,
  credits_per: "5 seconds" as const,
  quality: "Smooth.",
  speed: "A few minutes",
  takes_pictures: true,
  resolution: "720p" as const,
  default: true,
};

const box = (over: Partial<Parameters<typeof CreateBox>[0]> = {}) =>
  renderToString(
    <CreateBox
      actions={actions}
      models={[video]}
      channels={[{ value: "instagram/post", label: "Instagram post", group: "Instagram" }]}
      goals={[{ id: "g1", name: "More bookings" }]}
      day="2026-12-23"
      maxBytes={1000}
      canPlan
      {...over}
    />,
  );

/** The page as the server sends it, before its scripts are ready (t3 BUG 1, t5 B20). */
describe("the creation box before the page is ready", () => {
  it("names its action, so an early press is posted instead of sent as a GET", () => {
    const html = box();
    const form = html.slice(html.indexOf("<form"), html.indexOf(">", html.indexOf("<form")) + 1);
    expect(form).toMatch(/\baction="/);
    expect(form).not.toMatch(/method="get"/i);
  });

  it("sends the words with the press, and takes files only once it is ready", () => {
    const html = box();
    expect(html).toMatch(/<textarea[^>]*name="words"/);
    expect(html).toMatch(/<input[^>]*type="file"[^>]*disabled=""/);
    expect(html).toContain("Getting ready…");
  });

  it("names the inspiration a post covers only while making a post", () => {
    expect(box({ inspirationId: "i1", inspirationTitle: "Their monsoon reel" })).toContain("From your inspiration");
    expect(box({ inspirationId: "i1", inspirationTitle: "Their monsoon reel", initialMake: "video" })).not.toContain(
      "From your inspiration",
    );
  });

  it("offers no effort choice when a kind has only one model, and counts a video's credits in all", () => {
    const html = box({ initialMake: "video" }).replaceAll("<!-- -->", "");
    expect(html).not.toContain("How much effort");
    expect(html).toContain("Uses 150 credits");
    expect(html).toContain("for 5 seconds");
  });
});

describe("the inspiration drop before the page is ready", () => {
  it("names its action and has no button to press before a picture is chosen", () => {
    const html = renderToString(
      <InspirationDrop
        maxBytes={1000}
        actions={{ start: none, complete: async () => null, status: async () => "stored", kept: async () => null, keep: async () => null }}
      />,
    );
    const form = html.slice(html.indexOf("<form"), html.indexOf(">", html.indexOf("<form")) + 1);
    expect(form).toMatch(/\baction="/);
    expect(html).not.toContain('type="submit"');
  });
});

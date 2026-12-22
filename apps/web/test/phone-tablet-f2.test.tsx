import { readFileSync } from "node:fs";

import { Segmented, StepRail, Textarea } from "@mos/ui";
import { fitToText } from "../../../packages/ui/src/textarea";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

const post = vi.fn();
vi.mock("@/lib/api", () => ({
  api: async () => ({ GET: async () => ({ data: [] }), POST: post }),
}));
vi.mock("next/cache", () => ({ revalidatePath: () => undefined }));
vi.mock("next/navigation", () => ({
  redirect: (to: string) => {
    throw new Error(`redirect:${to}`);
  },
}));

const { addCompetitor } = await import("@/app/o/[org]/b/[brand]/setup/actions");

const form = (fields: Record<string, string>) => {
  const data = new FormData();
  for (const [k, v] of Object.entries(fields)) data.set(k, v);
  return data;
};

describe("setup competitors: Continue keeps a competitor typed in but not added", () => {
  beforeEach(() => post.mockReset());

  it("adds the typed competitor, then moves on", async () => {
    post.mockResolvedValue({ data: { name: "Chai Point" } });
    await expect(addCompetitor("o1", "b1", {}, form({ name: "Chai Point", then: "continue" }))).rejects.toThrow(
      "redirect:/o/o1/b/b1/setup?step=ads",
    );
    expect(post).toHaveBeenCalledOnce();
  });

  it("moves on with nothing typed, and asks for a name when only other boxes are filled", async () => {
    await expect(addCompetitor("o1", "b1", {}, form({ name: "", then: "continue" }))).rejects.toThrow("redirect:");
    const state = await addCompetitor("o1", "b1", {}, form({ name: "", notes: "Cheaper", then: "continue" }));
    expect(state.error).toMatch(/name/);
    expect(post).not.toHaveBeenCalled();
  });

  it("stays on the step when the add fails, so nothing typed is lost", async () => {
    post.mockResolvedValue({ error: { code: "conflict" } });
    const state = await addCompetitor("o1", "b1", {}, form({ name: "Chai Point", then: "continue" }));
    expect(state.error).toBeTruthy();
  });

  it("the setup page's Continue sends the add form", () => {
    const page = readFileSync(new URL("../app/o/[org]/b/[brand]/setup/page.tsx", import.meta.url), "utf8");
    expect(page).toMatch(/form=\{COMPETITOR_FORM\} name="then" value="continue" formNoValidate/);
  });
});

describe("library parts on small screens", () => {
  it("Segmented options never shrink or wrap (the track scrolls instead)", () => {
    const html = renderToStaticMarkup(
      <Segmented
        name="make"
        legend="What to make"
        options={[
          { value: "post", label: "A post" },
          { value: "picture", label: "A picture" },
        ]}
      />,
    );
    expect(html).toMatch(/data-slot="segmented-option" class="[^"]*shrink-0[^"]*whitespace-nowrap/);
  });

  it("Textarea grows with its text, up to a cap", () => {
    const html = renderToStaticMarkup(<Textarea name="t" defaultValue="hi" />);
    expect(html).toContain("[field-sizing:content]");
    expect(html).toContain("max-h-");
    const el = { style: { height: "" }, scrollHeight: 180, offsetHeight: 98, clientHeight: 96 } as unknown as HTMLTextAreaElement;
    fitToText(el);
    expect(el.style.height).toBe("182px");
  });

  it("StepRail keeps words only for the current step below lg", () => {
    const html = renderToStaticMarkup(
      <StepRail
        title="Setup steps"
        steps={[
          { key: "a", label: "Start here", href: "#a", state: "done" },
          { key: "b", label: "Your ads", href: "#b", state: "todo", current: true },
        ]}
      />,
    );
    expect(html).toMatch(/max-lg:sr-only">Start here/);
    expect(html).toMatch(/max-sm:sr-only">Your ads/);
  });
});

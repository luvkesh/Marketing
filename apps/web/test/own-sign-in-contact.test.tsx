import { readFileSync } from "node:fs";
import { join } from "node:path";

import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

vi.mock("@/app/sign-in/own-actions", () => ({ ownSignIn: async () => ({ step: "email" }) }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: () => undefined, push: () => undefined }) }));

import { OwnSignIn } from "@/components/own-sign-in";

describe("own sign-in, two-step with no code channel (t1-14)", () => {
  it("gives the address to write to as a mailto link, not a bare 'contact us'", () => {
    const html = renderToStaticMarkup(
      <OwnSignIn
        id="t"
        returnTo="/o"
        initial={{ step: "second_choose", email: "a@b.test", methods: [], channels: [], contact: "help@example.test" }}
      />,
    );
    expect(html).toContain("aren&#x27;t switched on yet");
    expect(html).toContain('href="mailto:help@example.test"');
  });

  it("is given the address by the server when no channel is switched on", () => {
    const src = readFileSync(join(__dirname, "..", "lib", "own-sign-in.ts"), "utf8");
    expect(src).toContain("found.channels.length === 0 ? { contact: contactEmail() } : {}");
  });
});

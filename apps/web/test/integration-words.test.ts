import { describe, expect, it } from "vitest";

import { problemState } from "@/lib/form";
import {
  channelName,
  connectAllText,
  readsLine,
  resourceName,
} from "@/lib/integrations";

describe("Connected accounts in plain words", () => {
  it("names channels and the data a sync reads", () => {
    expect(channelName("simulated")).toBe("Practice social account");
    expect(channelName("organic_search")).toBe("Google search");
    expect(channelName("something_new")).toBe("Something new");
    expect(resourceName("post_metrics")).toBe("Post numbers");
    expect(resourceName("message_templates")).toBe("Templates and Meta's review");
    expect(resourceName("messages")).toBe("Customer messages and delivery updates");
    expect(resourceName("brand_new_thing")).toBe("Brand new thing");
  });

  it("counts numbers with the right plural, and leaves out none", () => {
    expect(readsLine({ channel: "discord", metrics: ["reply_score"] })).toBe("Discord · 1 kind of number");
    expect(readsLine({ channel: "organic_search", metrics: ["a", "b", "c"] })).toBe("Google search · 3 kinds of numbers");
    expect(readsLine({ channel: "website", metrics: [] })).toBe("Website");
  });

  it("says which accounts were connected and which already were", () => {
    expect(connectAllText(['"Page"'], [])).toBe('Connected "Page".');
    expect(connectAllText(['"Page"', '"IG"'], ['"Old"'])).toBe('Connected 2 accounts: "Page", "IG". "Old" was already connected.');
    expect(connectAllText([], ['"A"', '"B"'])).toBe('"A", "B" were already connected.');
  });

  it("says a post that is already out has nothing to cancel", () => {
    expect(problemState({ code: "already_posted", title: "x", status: 409 }).error).toBe(
      "It is already posted there. Delete that post first, or update it.",
    );
  });
});

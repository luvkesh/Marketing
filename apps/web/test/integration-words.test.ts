import { describe, expect, it } from "vitest";

import { problemState } from "@/lib/form";
import {
  accountIdHint,
  channelName,
  connectAllText,
  fieldsInvalidMessage,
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
    expect(resourceName("brand_new_thing")).toBe("Brand new thing");
  });

  it("counts numbers with the right plural, and leaves out none", () => {
    expect(readsLine({ channel: "discord", metrics: ["reply_score"] })).toBe("Discord · 1 kind of number");
    expect(readsLine({ channel: "organic_search", metrics: ["a", "b", "c"] })).toBe("Google search · 3 kinds of numbers");
    expect(readsLine({ channel: "website", metrics: [] })).toBe("Website");
  });

  it("gives the Account ID hint of the platform chosen", () => {
    expect(accountIdHint({ platform: "amazon_ses" })).toContain("ap-south-1:mail.example.com:marketing");
    expect(accountIdHint({ platform: "simulated_linkedin", simulated: true })).toContain("demo numbers");
    expect(accountIdHint({ platform: "simulated_linkedin", simulated: true })).not.toContain("SES");
    expect(accountIdHint({ platform: "mastodon" })).toBe("The platform's own ID for the page or account.");
  });

  it("names the fields that do not look right in one sentence", () => {
    expect(fieldsInvalidMessage(["Your channel", "Bot token"], "Telegram")).toBe(
      "Check your channel and bot token: they do not look like what Telegram shows. Copy them again from Telegram's settings.",
    );
    expect(fieldsInvalidMessage(["LINE channel access token"], "LINE")).toBe(
      "Check LINE channel access token: it does not look like what LINE shows. Copy it again from LINE's settings.",
    );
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

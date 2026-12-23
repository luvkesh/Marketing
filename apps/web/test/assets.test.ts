import { describe, expect, it } from "vitest";

import {
  type Asset,
  type AssetVersion,
  cardPictures,
  pickBlocked,
  dimensions,
  imageType,
  dayLabel,
  isPractice,
  isVideo,
  licenceBadge,
  licenceMissing,
  licensorName,
  tooWideForRound,
  videoPriceLine,
  provenance,
  scanLabel,
  versionReason,
  workingFileBadge,
  refusalWords,
  videoEndedWords,
} from "@/lib/assets";

const version = (fields: Partial<AssetVersion>): AssetVersion =>
  ({
    id: "v",
    asset_id: "a",
    version: 1,
    origin: "uploaded",
    status: "stored",
    status_reason: null,
    filename: "a.png",
    declared_type: "image/png",
    detected_type: "image/png",
    size_bytes: 10,
    sha256: null,
    phash: null,
    width: 1080,
    height: 1350,
    duration_ms: null,
    duplicate_of_id: null,
    similar_to: [],
    generation: null,
    cost_nanos: null,
    scan_status: "clean",
    created_by_type: "user",
    created_by_id: null,
    created_at: "2026-12-14T00:00:00Z",
    verified_at: null,
    ...fields,
  }) as AssetVersion;

describe("imageType", () => {
  it("takes an accepted browser type, else the extension, else nothing", () => {
    expect(imageType({ name: "a.png", type: "image/png" })).toBe("image/png");
    expect(imageType({ name: "photo.JPEG", type: "" })).toBe("image/jpeg");
    expect(imageType({ name: "logo.svg", type: "image/svg+xml" })).toBeNull();
  });
});

describe("provenance", () => {
  it("says how each version was made, with cost and render findings", () => {
    expect(provenance(version({}))).toBe("Uploaded");
    const generated = version({
      origin: "generated",
      cost_nanos: 40_000_000,
      generation: { provider: "fake", model: "fake-image-1", aspect_ratio: "4:5", seed: 7, currency: "USD" },
    });
    expect(provenance(generated)).toBe("Made with Practice pictures, shape 4:5, variation 7, $0.04");
    const rendered = version({
      origin: "rendered",
      generation: { template_version: 2, logo: false, findings: [{ slot: "headline", rule: "low" }] },
    });
    expect(provenance(rendered)).toBe("Rendered from template version 2, no logo, 1 contrast finding");
    expect(dimensions(version({}))).toBe("1080 × 1350");
    expect(dimensions(version({ width: null }))).toBeNull();
  });

  it("names the video maker's cuts and voice-overs, and never prints a missing detail", () => {
    const cut = version({
      origin: "rendered",
      declared_type: "video/mp4",
      detected_type: "video/mp4",
      generation: { renderer: "video_maker@1", format: "reel", duration_ms: 12_000, width: 1080, height: 1920 },
    });
    expect(provenance(cut)).toBe("Made in the video maker, cut for Instagram Reels, 12 s");
    const voice = version({
      origin: "generated",
      declared_type: "audio/mpeg",
      detected_type: "audio/mpeg",
      cost_nanos: 900_000,
      generation: { provider: "polly", model: "generative", voice: "Kajal", language: "en-IN", currency: "USD" },
    });
    expect(provenance(voice)).toContain("Voice-over read by Kajal, made with Amazon Polly");
    const bare = version({ origin: "generated", generation: { provider: "gemini", model: "gemini-3-pro-image" } });
    expect(provenance(bare)).toBe("Made with Nano Banana Pro");
    for (const v of [cut, voice, bare, version({ origin: "rendered", generation: {} })]) {
      expect(provenance(v)).not.toContain("undefined");
    }
  });
});

describe("studio pictures", () => {
  it("say they come from the photo, and who drew what", () => {
    const cutout = version({
      origin: "generated",
      cost_nanos: 70_000_000,
      generation: { kind: "cutout", provider: "bedrock", model: "remove-bg", currency: "USD" },
    });
    expect(provenance(cutout)).toBe("Product cut out of your photo with Amazon Bedrock, $0.07");
    const plain = version({
      origin: "generated",
      cost_nanos: 0,
      generation: { kind: "picture", look: "soft_grey", shape: "1:1", provider: null, model: null },
    });
    expect(provenance(plain)).toBe("Studio picture from your photo, soft grey look, shape 1:1, drawn here at no cost");
    const scene = version({
      origin: "generated",
      cost_nanos: 70_000_000,
      generation: { kind: "picture", look: "marble", shape: "4:5", provider: "bedrock", model: "inpaint", currency: "USD" },
    });
    expect(provenance(scene)).toBe(
      "Studio picture from your photo, marble look, shape 4:5, background made with Amazon Bedrock, $0.07",
    );
  });
});

describe("generated videos", () => {
  it("say how long, how large and what they cost", () => {
    const clip = version({
      origin: "generated",
      declared_type: "video/mp4",
      detected_type: "video/mp4",
      cost_nanos: 7_500_000_000,
      generation: {
        provider: "bedrock",
        model: "luma.ray-v2:0",
        seconds: 5,
        resolution: "720p",
        aspect_ratio: "9:16",
        currency: "USD",
      },
    });
    expect(isVideo(clip)).toBe(true);
    expect(isVideo(version({}))).toBe(false);
    expect(provenance(clip)).toBe("Made with Luma Ray2, 5 s at 720p, shape 9:16, $7.50");
  });
});

describe("checks in words", () => {
  it("says a refused file was never scanned, and why it was refused", () => {
    expect(scanLabel("pending", "rejected")).toBe("Not scanned: refused before the scan");
    expect(scanLabel("pending", "verifying")).toBe("Virus scan: waiting");
    expect(scanLabel("clean", "stored")).toBe("Virus scan: clean");
    expect(versionReason("unsupported_type")).toBe("Not a PNG, JPEG or WebP image.");
    expect(versionReason("odd_reason")).toBe("Odd reason");
  });

  it("says why a picture was refused, and why a video did not start", () => {
    expect(refusalWords("image_too_large")).toMatch(/too big: up to 20,000 pixels/);
    expect(refusalWords("unsupported_type")).toBe("Not a PNG, JPEG or WebP image.");
    expect(refusalWords(null)).toBeNull();
    expect(videoEndedWords({ status: "over_budget", error_kind: "credits_exhausted" })).toMatch(/credits cannot pay/);
    expect(videoEndedWords({ status: "failed", error_kind: "video_failed" })).toMatch(/Nothing was charged\.$/);
  });
});

describe("names of the AI that made a file (t5 B7, B22)", () => {
  it("never shows a provider key or a model id", () => {
    for (const [provider, model] of [
      ["fake", "fake-image-1"],
      ["fake", "fake-video-1"],
      ["bedrock", "stability.sd3-5-large-v1:0"],
      ["gemini", "some-new-model"],
      ["unknown", "unknown-1"],
    ]) {
      const v = version({ origin: "generated", generation: { provider, model, aspect_ratio: "1:1" } });
      expect(provenance(v)).not.toContain(model);
      expect(provenance(v)).not.toMatch(/\bfake\b/);
    }
    expect(provenance(version({ origin: "generated", generation: { provider: "fake", model: "fake-image-1" } }))).toBe(
      "Made with Practice pictures",
    );
  });

  it("reads a recorded licensor as the model's name, and keeps a person's words", () => {
    expect(licensorName("fake (fake-video-1)")).toBe("Practice video");
    expect(licensorName("polly (generative, voice Kajal)")).toBe("Amazon Polly, voice Kajal");
    expect(licensorName("bedrock (stability.sd3-5-large-v1:0)")).toBe("Stable Diffusion 3.5 Large");
    expect(licensorName("Getty Images (licence 42)")).toBe("Getty Images (licence 42)");
    expect(licensorName("Pexels")).toBe("Pexels");
  });

  it("knows the practice files, which are not for posting", () => {
    expect(isPractice(version({ origin: "generated", generation: { provider: "fake", model: "fake-image-1" } }))).toBe(true);
    expect(isPractice(version({ origin: "generated", generation: { provider: "bedrock", model: "x" } }))).toBe(false);
    expect(isPractice(null)).toBe(false);
    // r2 B17: a picture drawn here from a practice cut-out is a practice file too.
    expect(isPractice(version({ origin: "generated", generation: { kind: "picture", provider: null, cutout_provider: "fake" } }))).toBe(true);
    expect(workingFileBadge(["cut-out", "product-photo"])).toBe("Cut-out for Studio pictures");
    expect(workingFileBadge(["product-photo"])).toBeNull();
  });
});

describe("the library's words follow what is chosen (t5 B3, B9, B10, B22)", () => {
  it("prices the video for the length and size picked", () => {
    const perSecond = { "720p": 100_000_000, "540p": 50_000_000 };
    expect(videoPriceLine(perSecond, "USD", 5, "720p")).toBe("About $0.50 for 5 seconds at 720p, charged once it is made.");
    expect(videoPriceLine(perSecond, "USD", 9, "540p")).toBe("About $0.45 for 9 seconds at 540p, charged once it is made.");
    expect(videoPriceLine({}, "USD", 5, "720p")).toBeNull();
    expect(videoPriceLine(perSecond, null, 5, "720p")).toBeNull();
  });

  it("asks for what the way of holding the right needs, in its own words", () => {
    expect(licenceMissing("owned", null, null)).toBeNull();
    expect(licenceMissing("public_domain", null, null)).toBeNull();
    expect(licenceMissing("generated", " ", null)).toBe("Name the AI that made the file.");
    expect(licenceMissing("generated", "Practice pictures", null)).toBeNull();
    expect(licenceMissing("licensed", null, "x")).toBe("Name who licenses the file to you.");
    expect(licenceMissing("licensed", "Getty", "")).toBe("Write the terms of the licence.");
  });

  it("writes days as the rest of the page does", () => {
    expect(dayLabel("2026-12-28")).toBe("28 Dec 2026");
    expect(dayLabel("soon")).toBe("soon");
  });

  it("never calls a practice file OK to use", () => {
    const practice = version({ origin: "generated", generation: { provider: "fake", model: "fake-image-1" } });
    expect(licenceBadge({ licence_state: "valid", current_version: practice })).toEqual({
      label: "Practice file: not for posting",
      tone: "warning",
    });
    expect(licenceBadge({ licence_state: "valid", current_version: version({}) })).toEqual({ label: "OK to use", tone: "success" });
    expect(licenceBadge({ licence_state: "missing", current_version: practice }).label).toBe("No right to use");
  });

  it("keeps a wide logo out of the round account button", () => {
    expect(tooWideForRound(600, 200)).toBe(true);
    expect(tooWideForRound(400, 200)).toBe(false);
    expect(tooWideForRound(200, 200)).toBe(false);
    expect(tooWideForRound(10, 0)).toBe(false);
  });
});

describe("cardPictures (r1-N4)", () => {
  const asset = (id: string, licence = "valid", provider?: string) =>
    ({
      id,
      title: `Picture ${id}`,
      licence_state: licence,
      current_version: { id: `v-${id}`, generation: provider ? { provider } : {} },
    }) as unknown as Asset;
  const src = (v: string) => `/f/${v}`;

  it("puts the box's pictures first and ticks them, as many as the post takes", () => {
    const { pictures, initial } = cardPictures([asset("a"), asset("b")], [asset("b"), asset("c")], 1, src);
    expect(pictures.map((p) => p.id)).toEqual(["v-b", "v-c", "v-a"]);
    expect(initial).toEqual(["v-b"]);
    expect(cardPictures([asset("a")], [asset("b"), asset("c")], null, src).initial).toEqual(["v-b", "v-c"]);
  });

  it("marks practice files and keeps files without a right to use from being ticked", () => {
    const { pictures, initial } = cardPictures([asset("p", "valid", "fake")], [asset("m", "missing")], null, src);
    expect(pictures.find((p) => p.id === "v-p")).toMatchObject({ note: "Practice file: not for posting", blocked: null });
    expect(pictures.find((p) => p.id === "v-m")?.blocked).toContain("No right to use is recorded");
    expect(initial).toEqual([]);
    expect(pickBlocked({ licence_state: "valid" })).toBeNull();
    expect(pickBlocked({ licence_state: "expired" })).toBe("The right to use it has ended.");
  });
});

import { Disclosure, Field, FieldGroup, Input, Segmented, Select } from "@mos/ui";

import type { FormatId, Presenter, TrendingSounds, VideoOptions } from "@/lib/video-maker";

import { TrendingSoundPicker, VideoBasics } from "./plan-fields";
import { VoicePicker } from "./voice-picker";

type Picture = { versionId: string; title: string };

/**
 * "Plan it for me": the name, the idea, the sizes and the length, and the AI writes the
 * hook, the scenes and the ending. How the idea comes across, the person's own words,
 * the voice-over and who or what is in it are optional, under "Fine-tune".
 */
export function DirectorFields({
  options,
  people,
  products,
  sounds,
  trending,
}: {
  options: Pick<VideoOptions, "min_seconds" | "max_seconds" | "paces" | "voice_overs" | "languages" | "voices">;
  people: Presenter[];
  products: Picture[];
  sounds: Picture[];
  trending: TrendingSounds;
}) {
  const formats: FormatId[] = ["reel", "post"];
  return (
    <div className="flex flex-col gap-5">
      <VideoBasics
        options={options}
        title=""
        idea=""
        target={15}
        formats={formats}
        prefix="ai_"
        description="Give it a name and the one idea. The AI writes the hook, the scenes and the ending, and you change anything you like before it is made."
      />
      <Disclosure label="Fine-tune (optional)" openLabel="Hide the fine-tuning" keepMounted>
        <div className="flex flex-col gap-5 pt-3">
          <FieldGroup title="How the idea comes across">
            <Segmented
              name="inception"
              legend="The idea is"
              defaultValue="indirect"
              options={[
                { value: "indirect", label: "Shown, not said", hint: "The idea's words stay off screen" },
                { value: "direct", label: "Said outright", hint: "The words say the idea" },
              ]}
            />
            <Segmented
              name="pace"
              legend="Pace"
              defaultValue="comfortable"
              options={options.paces.map((p) => ({ value: p.id, label: p.label }))}
            />
          </FieldGroup>
          <FieldGroup title="Your own words" description="Leave them empty and the AI writes them.">
            <Field id="ai_hook_words" label="The hook's words" hint="On screen from the first frame.">
              <Input id="ai_hook_words" name="hook_words" maxLength={80} />
            </Field>
            <Field id="ai_ending_words" label="The ending's words" hint="What people should do next, like: Book your Christmas trip.">
              <Input id="ai_ending_words" name="ending_words" maxLength={80} />
            </Field>
          </FieldGroup>
          {options.voice_overs ? (
            <FieldGroup title="The voice-over">
              {/* The language and voice show only once lines are to be said aloud. */}
              <div className="group/voice flex flex-col gap-4">
                <label className="flex items-center gap-2 text-sm">
                  <input type="checkbox" name="voice_over" /> Write lines to be said aloud
                </label>
                <div className="hidden group-has-[input:checked]/voice:block">
                  <VoicePicker languages={options.languages} voices={options.voices} language="en-IN" voice={null} prefix="ai_" />
                </div>
              </div>
            </FieldGroup>
          ) : null}
          <FieldGroup title="People, product and music">
            <Field id="ai_presenter_id" label="Person in the video">
              <Select id="ai_presenter_id" name="presenter_id" defaultValue="">
                <option value="">No person</option>
                {people.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                    {p.kind === "ai_made" ? " (AI-made)" : ""}
                  </option>
                ))}
              </Select>
            </Field>
            <Field id="ai_product_version_id" label="Product picture">
              <Select id="ai_product_version_id" name="product_version_id" defaultValue="">
                <option value="">No product picture</option>
                {products.map((p) => (
                  <option key={p.versionId} value={p.versionId}>
                    {p.title}
                  </option>
                ))}
              </Select>
            </Field>
            <TrendingSoundPicker trending={trending} chosen={null} prefix="ai_" />
            <Field id="ai_music_version_id" label="Music" hint="Left out when a trending sound is picked.">
              <Select id="ai_music_version_id" name="music_version_id" defaultValue="">
                <option value="">No music</option>
                {sounds.map((p) => (
                  <option key={p.versionId} value={p.versionId}>
                    {p.title}
                  </option>
                ))}
              </Select>
            </Field>
          </FieldGroup>
        </div>
      </Disclosure>
    </div>
  );
}

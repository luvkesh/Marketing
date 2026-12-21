import { Field, FieldGroup, Input, Segmented, Select, Textarea } from "@mos/ui";

import {
  CAMERA_LABEL,
  FORMAT_HINT,
  FORMAT_LABEL,
  FORMATS,
  type FormatId,
  HOOK_LABEL,
  type Presenter,
  SCENE_ROWS,
  type Storyboard,
  type VideoOptions,
  voiceLabel,
} from "@/lib/video-maker";

type Picture = { versionId: string; title: string };

/** The plan's fields: hook first, then the scenes, the ending, and the look that plants the idea. */
export function PlanFields({
  options,
  people,
  products,
  sounds,
  board,
  title,
  target,
  formats,
  presenterId,
  productId,
  musicId,
}: {
  options: Omit<VideoOptions, "hook_seconds"> & { hook_seconds: readonly number[] };
  people: Presenter[];
  products: Picture[];
  sounds: Picture[];
  board: Storyboard;
  title: string;
  target: number;
  formats: FormatId[];
  presenterId?: string | null;
  productId?: string | null;
  musicId?: string | null;
}) {
  const hookMin = options.hook_seconds[0] ?? 2;
  const hookMax = options.hook_seconds[1] ?? 5;
  const cues = board.cues ?? options.starting_cues;
  const cameras = Object.entries(CAMERA_LABEL);
  const rows = Array.from({ length: SCENE_ROWS }, (_, i) => board.scenes[i] ?? null);
  const speaks = options.voice_overs;
  const narration = board.narration ?? { language: "en-IN", voice: null };
  return (
    <div className="flex flex-col gap-5">
      <FieldGroup title="The video" description="Its name, how long it runs and the sizes to make.">
        <Field id="title" label="Name">
          <Input id="title" name="title" defaultValue={title} maxLength={200} required />
        </Field>
        <Field
          id="target_seconds"
          label="Length in seconds"
          hint={`${options.min_seconds} to ${options.max_seconds} seconds. The shots below should add up to about this.`}
        >
          <Input
            id="target_seconds"
            name="target_seconds"
            type="number"
            min={options.min_seconds}
            max={options.max_seconds}
            defaultValue={target}
            required
          />
        </Field>
        <fieldset className="flex flex-col gap-2">
          <legend className="text-[13px] font-medium text-fg">Sizes</legend>
          <p className="text-[13px] text-fg-muted">
            The video is made once and cut to each size, with the words placed again for each one.
          </p>
          <div className="flex flex-wrap gap-4">
            {FORMATS.map((f) => (
              <label key={f} className="flex items-start gap-2 text-sm">
                <input type="checkbox" name="formats" value={f} defaultChecked={formats.includes(f)} className="mt-1" />
                <span>
                  {FORMAT_LABEL[f]}
                  <span className="block text-[13px] text-fg-muted">{FORMAT_HINT[f]}</span>
                </span>
              </label>
            ))}
          </div>
        </fieldset>
      </FieldGroup>

      <FieldGroup
        title="The idea"
        description="One idea the viewer should leave with. Say it outright, or let the look and pace say it for you."
      >
        <Field id="idea" label="The idea" hint="For example: this is quiet luxury, made to last.">
          <Input id="idea" name="idea" defaultValue={board.idea} maxLength={200} required />
        </Field>
        <Segmented
          name="inception"
          legend="How the idea comes across"
          defaultValue={board.inception}
          options={[
            { value: "indirect", label: "Shown, not said", hint: "The idea's words stay off screen" },
            { value: "direct", label: "Said outright", hint: "The words say the idea" },
          ]}
        />
        <Field id="feeling" label="The feeling" hint="For example: calm and assured, or excited.">
          <Input id="feeling" name="feeling" defaultValue={board.feeling ?? ""} maxLength={120} />
        </Field>
        <Segmented
          name="pace"
          legend="Pace"
          defaultValue={board.pace ?? "comfortable"}
          options={options.paces.map((p) => ({ value: p.id, label: p.label }))}
        />
      </FieldGroup>

      <FieldGroup
        title="The hook"
        description={`The first ${hookMin}–${hookMax} seconds. Its words are on screen from the very first frame.`}
      >
        <Field id="hook_kind" label="Kind of hook">
          <Select id="hook_kind" name="hook_kind" defaultValue={board.hook.kind}>
            {options.hook_kinds.map((k) => (
              <option key={k} value={k}>
                {HOOK_LABEL[k as keyof typeof HOOK_LABEL] ?? k}
              </option>
            ))}
          </Select>
        </Field>
        <Field id="hook_words" label="Words on screen" hint="A few words that make people stay.">
          <Input id="hook_words" name="hook_words" defaultValue={board.hook.on_screen} maxLength={80} required />
        </Field>
        <Field id="hook_visual" label="What the shot shows">
          <Textarea id="hook_visual" name="hook_visual" defaultValue={board.hook.visual} maxLength={800} rows={2} required />
        </Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field id="hook_seconds" label="Seconds">
            <Input
              id="hook_seconds"
              name="hook_seconds"
              type="number"
              step="0.5"
              min={1}
              max={9}
              defaultValue={board.hook.seconds}
            />
          </Field>
          <Field id="hook_camera" label="Camera">
            <Select id="hook_camera" name="hook_camera" defaultValue={board.hook.camera ?? "slow_push_in"}>
              {cameras.map(([v, l]) => (
                <option key={v} value={v}>
                  {l}
                </option>
              ))}
            </Select>
          </Field>
        </div>
        {speaks ? <SaidAloud id="hook_voice" value={board.hook.voice} /> : null}
        <ShotTicks prefix="hook" presenter={board.hook.presenter} product={board.hook.use_product_picture} logo={board.hook.logo_in_scene} />
      </FieldGroup>

      <FieldGroup
        title="Scenes"
        description="Change the camera and the shot length from scene to scene, so a long video never feels the same."
      >
        {rows.map((scene, i) => {
          const n = i + 1;
          return (
            <fieldset key={n} className="flex flex-col gap-3 border-t border-border/60 pt-4 first:border-t-0 first:pt-0">
              <legend className="text-[13px] font-medium text-fg">
                Scene {n}
                {n > 1 ? <span className="text-fg-muted"> (leave empty to skip)</span> : null}
              </legend>
              <Field id={`scene${n}_visual`} label="What the shot shows">
                <Textarea
                  id={`scene${n}_visual`}
                  name={`scene${n}_visual`}
                  defaultValue={scene?.visual ?? ""}
                  maxLength={800}
                  rows={2}
                  required={n === 1}
                />
              </Field>
              <Field id={`scene${n}_words`} label="Words on screen (optional)">
                <Input id={`scene${n}_words`} name={`scene${n}_words`} defaultValue={scene?.on_screen ?? ""} maxLength={120} />
              </Field>
              <div className="grid gap-4 sm:grid-cols-3">
                <Field id={`scene${n}_seconds`} label="Seconds">
                  <Input
                    id={`scene${n}_seconds`}
                    name={`scene${n}_seconds`}
                    type="number"
                    step="0.5"
                    min={0.5}
                    max={15}
                    defaultValue={scene?.seconds ?? 3}
                  />
                </Field>
                <Field id={`scene${n}_camera`} label="Camera">
                  <Select id={`scene${n}_camera`} name={`scene${n}_camera`} defaultValue={scene?.camera ?? "static"}>
                    {cameras.map(([v, l]) => (
                      <option key={v} value={v}>
                        {l}
                      </option>
                    ))}
                  </Select>
                </Field>
                <Field id={`scene${n}_place`} label="Words sit">
                  <Select id={`scene${n}_place`} name={`scene${n}_place`} defaultValue={scene?.text_place ?? "lower"}>
                    <option value="upper">Near the top</option>
                    <option value="middle">In the middle</option>
                    <option value="lower">Near the bottom</option>
                  </Select>
                </Field>
              </div>
              {speaks ? <SaidAloud id={`scene${n}_voice`} value={scene?.voice} /> : null}
              <ShotTicks
                prefix={`scene${n}`}
                presenter={scene?.presenter}
                product={scene?.use_product_picture}
                logo={scene?.logo_in_scene}
              />
            </fieldset>
          );
        })}
      </FieldGroup>

      <FieldGroup title="The ending" description="What to do next. Your logo appears with it, as part of the scene.">
        <Field id="ending_words" label="Words on screen" hint="For example: Visit the atelier.">
          <Input id="ending_words" name="ending_words" defaultValue={board.ending.on_screen} maxLength={80} required />
        </Field>
        <Field id="ending_visual" label="What the shot shows (optional)" hint="Leave empty to hold the last scene.">
          <Textarea id="ending_visual" name="ending_visual" defaultValue={board.ending.visual ?? ""} maxLength={800} rows={2} />
        </Field>
        <Field id="ending_seconds" label="Seconds">
          <Input
            id="ending_seconds"
            name="ending_seconds"
            type="number"
            step="0.5"
            min={1}
            max={9}
            defaultValue={board.ending.seconds}
          />
        </Field>
        {speaks ? <SaidAloud id="ending_voice" value={board.ending.voice} /> : null}
        <div className="flex flex-col gap-2 text-sm">
          <label className="flex items-center gap-2">
            <input type="checkbox" name="ending_presenter" defaultChecked={board.ending.presenter ?? false} /> The person is in it
          </label>
          <label className="flex items-center gap-2">
            <input type="checkbox" name="ending_no_logo" defaultChecked={board.ending.logo_reveal === false} /> No logo at the end
          </label>
        </div>
      </FieldGroup>

      {speaks ? (
        <FieldGroup
          title="The voice-over"
          description="Shots with words to say aloud are read in one voice, at the pace you chose. Leave the voice to us and each new video gets a voice you have not used lately."
        >
          <div className="grid gap-4 sm:grid-cols-2">
            <Field id="language" label="Language" hint="Write the lines in this language.">
              <Select id="language" name="language" defaultValue={narration.language}>
                {options.languages.map((l) => (
                  <option key={l.id} value={l.id}>
                    {l.label}
                  </option>
                ))}
              </Select>
            </Field>
            <Field id="voice" label="Voice">
              <Select id="voice" name="voice" defaultValue={narration.voice ?? ""}>
                <option value="">Pick one I have not used lately</option>
                {options.voices.map((v) => (
                  <option key={v.id} value={v.id}>
                    {voiceLabel(v, options.languages)}
                  </option>
                ))}
              </Select>
            </Field>
          </div>
        </FieldGroup>
      ) : null}

      <FieldGroup
        title="The look"
        description="Fewer words, a fine typeface and a calm pace say luxury without saying it. Bold type and quick cuts say energy."
      >
        <Segmented
          name="look"
          legend="Words on screen"
          defaultValue={cues.look ?? "clean"}
          options={options.looks.map((l) => ({ value: l.id, label: l.label, hint: `Up to ${l.max_words} words` }))}
        />
        <Field id="font" label="Typeface">
          <Select id="font" name="font" defaultValue={cues.font ?? "clean_sans"}>
            {options.fonts.map((f) => (
              <option key={f.id} value={f.id}>
                {f.label}
              </option>
            ))}
          </Select>
        </Field>
        <Field id="palette" label="Text colours" hint="Up to four colour codes, like #F5F1EA.">
          <Input id="palette" name="palette" defaultValue={(cues.palette ?? []).join(" ")} maxLength={40} />
        </Field>
        <Field id="tonality" label="Tone of the words" hint="For example: quiet, assured, few words.">
          <Input id="tonality" name="tonality" defaultValue={cues.tonality ?? ""} maxLength={200} />
        </Field>
        <Field id="music_mood" label="Music mood" hint="For example: soft piano, slow. Pick a sound below that fits.">
          <Input id="music_mood" name="music_mood" defaultValue={cues.music_mood ?? ""} maxLength={120} />
        </Field>
      </FieldGroup>

      <FieldGroup title="People, product and music" description="All optional.">
        <Field id="presenter_id" label="Person in the video">
          <Select id="presenter_id" name="presenter_id" defaultValue={presenterId ?? ""}>
            <option value="">No person</option>
            {people.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
                {p.kind === "ai_made" ? " (AI-made)" : ""}
              </option>
            ))}
          </Select>
        </Field>
        <Field id="product_version_id" label="Product picture" hint="Shots ticked “Show the product” start from it.">
          <Select id="product_version_id" name="product_version_id" defaultValue={productId ?? ""}>
            <option value="">No product picture</option>
            {products.map((p) => (
              <option key={p.versionId} value={p.versionId}>
                {p.title}
              </option>
            ))}
          </Select>
        </Field>
        <Field id="music_version_id" label="Music" hint="A licensed sound from your Media library or the free libraries.">
          <Select id="music_version_id" name="music_version_id" defaultValue={musicId ?? ""}>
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
  );
}

function SaidAloud({ id, value }: { id: string; value?: string | null }) {
  return (
    <Field id={id} label="Said aloud (optional)" hint="A short line the voice-over reads in this shot.">
      <Input id={id} name={id} defaultValue={value ?? ""} maxLength={300} />
    </Field>
  );
}

function ShotTicks({
  prefix,
  presenter,
  product,
  logo,
}: {
  prefix: string;
  presenter?: boolean | null;
  product?: boolean | null;
  logo?: boolean | null;
}) {
  return (
    <div className="flex flex-wrap gap-4 text-sm">
      <label className="flex items-center gap-2">
        <input type="checkbox" name={`${prefix}_presenter`} defaultChecked={presenter ?? false} /> The person is in it
      </label>
      <label className="flex items-center gap-2">
        <input type="checkbox" name={`${prefix}_product`} defaultChecked={product ?? false} /> Show the product
      </label>
      <label className="flex items-center gap-2">
        <input type="checkbox" name={`${prefix}_logo`} defaultChecked={logo ?? false} /> Logo inside the scene (on a sign or package)
      </label>
    </div>
  );
}

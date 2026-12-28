import { Disclosure, Field, FieldGroup, Input, Segmented, Select, Textarea } from "@mos/ui";

import {
  CAMERA_LABEL,
  FORMAT_HINT,
  FORMAT_LABEL,
  FORMATS,
  type FormatId,
  HOOK_LABEL,
  type Presenter,
  SCENE_CAMERAS,
  SCENE_ROWS,
  soundValue,
  type Storyboard,
  type TrendingSounds,
  type VideoOptions,
  wordsOnScreen,
} from "@/lib/video-maker";

import { SceneRows } from "./scene-rows";
import { VoicePicker } from "./voice-picker";

type Picture = { versionId: string; title: string };

/**
 * The plan's fields, short by default: the video, its idea, the hook, one scene and the
 * ending. Everything else (timing, camera, voice, logo, look, music) is under "Fine-tune"
 * and keeps its default until opened. Closed panels stay in the form, so they submit.
 */
export function PlanFields({
  options,
  people,
  products,
  sounds,
  trending,
  board,
  title,
  target,
  formats,
  presenterId,
  productId,
  musicId,
}: {
  options: Omit<VideoOptions, "hook_seconds"> & {
    hook_seconds: readonly number[];
  };
  people: Presenter[];
  products: Picture[];
  sounds: Picture[];
  trending: TrendingSounds;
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
  const shown = Math.max(1, board.scenes.length);
  const sceneRows = rows.map((scene, i) => {
    const n = i + 1;
    return (
      <fieldset key={n} className="flex flex-col gap-3 border-t border-border/60 pt-4">
        <legend className="text-[0.8125rem] font-medium text-fg">Scene {n}</legend>
        <Field
          id={`scene${n}_visual`}
          label="What happens in this scene"
          hint="Describe it like a film shot: who or what, where, the light, what moves."
        >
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
        <Disclosure label="Fine-tune this scene" openLabel="Hide" keepMounted>
          <div className="flex flex-col gap-3 pt-3">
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
                <Select
                  id={`scene${n}_camera`}
                  name={`scene${n}_camera`}
                  defaultValue={scene?.camera ?? SCENE_CAMERAS[i % SCENE_CAMERAS.length]}
                >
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
            <ShotTicks prefix={`scene${n}`} presenter={scene?.presenter} product={scene?.use_product_picture} logo={scene?.logo_in_scene} />
          </div>
        </Disclosure>
      </fieldset>
    );
  });
  const logoEnd = board.ending.logo_reveal === false ? "none" : (board.ending.logo_place ?? "with_words");
  return (
    <div className="flex flex-col gap-5">
      <VideoBasics options={options} title={title} idea={board.idea} target={target} formats={formats} />

      <FieldGroup
        title="The hook"
        description={`The first ${hookMin}–${hookMax} seconds decide whether people stay. Its words are on screen from the very first frame.`}
      >
        <Field id="hook_words" label="Words on screen" hint="A few words that make people stay.">
          {/* Words the AI did not write are left empty to write, never put on screen. */}
          <Input
            id="hook_words"
            name="hook_words"
            defaultValue={wordsOnScreen(board.hook.on_screen)}
            placeholder="Write the hook's words"
            maxLength={80}
            required
          />
        </Field>
        <Field id="hook_visual" label="What people see">
          <Textarea id="hook_visual" name="hook_visual" defaultValue={board.hook.visual} maxLength={800} rows={2} required />
        </Field>
        <Disclosure label="Fine-tune the hook" openLabel="Hide" keepMounted>
          <div className="flex flex-col gap-3 pt-3">
            <div className="grid gap-4 sm:grid-cols-3">
              <Field id="hook_kind" label="Kind of hook">
                <Select id="hook_kind" name="hook_kind" defaultValue={board.hook.kind}>
                  {options.hook_kinds.map((k) => (
                    <option key={k} value={k}>
                      {HOOK_LABEL[k as keyof typeof HOOK_LABEL] ?? k}
                    </option>
                  ))}
                </Select>
              </Field>
              <Field id="hook_seconds" label="Seconds">
                <Input id="hook_seconds" name="hook_seconds" type="number" step="0.5" min={1} max={9} defaultValue={board.hook.seconds} />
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
            <ShotTicks
              prefix="hook"
              presenter={board.hook.presenter}
              product={board.hook.use_product_picture}
              logo={board.hook.logo_in_scene}
            />
          </div>
        </Disclosure>
      </FieldGroup>

      <FieldGroup title="Scenes" description="Start with one. Add more when the idea needs them.">
        <SceneRows rows={sceneRows} shown={shown} />
      </FieldGroup>

      <FieldGroup title="The ending" description="What people should do next. Your logo appears with it, as part of the frame.">
        <Field id="ending_words" label="Words on screen" hint="For example: Book your Christmas trip.">
          <Input
            id="ending_words"
            name="ending_words"
            defaultValue={wordsOnScreen(board.ending.on_screen)}
            placeholder="Write the ending's words"
            maxLength={80}
            required
          />
        </Field>
        <Disclosure label="Fine-tune the ending and the logo" openLabel="Hide" keepMounted>
          <div className="flex flex-col gap-3 pt-3">
            <div className="grid gap-4 sm:grid-cols-2">
              <Field id="logo_end" label="Logo at the end">
                <Select id="logo_end" name="logo_end" defaultValue={logoEnd}>
                  <option value="with_words">With the words, above them</option>
                  <option value="upper">Near the top</option>
                  <option value="middle">In the middle</option>
                  <option value="lower">Near the bottom</option>
                  <option value="none">No logo at the end</option>
                </Select>
              </Field>
              <Field id="logo_size" label="Logo size">
                <Select id="logo_size" name="logo_size" defaultValue={board.ending.logo_size ?? "medium"}>
                  <option value="small">Small</option>
                  <option value="medium">Medium</option>
                  <option value="large">Large</option>
                </Select>
              </Field>
            </div>
            <p className="text-[0.8125rem] text-fg-muted">
              To show the logo inside a scene, on a sign, a cup or a package, open that scene&apos;s fine-tune and tick it.
            </p>
            <Field id="ending_visual" label="What people see (optional)" hint="Leave empty to hold the last scene.">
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
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" name="ending_presenter" defaultChecked={board.ending.presenter ?? false} /> The person is in it
            </label>
          </div>
        </Disclosure>
      </FieldGroup>

      <Disclosure label="Fine-tune the style, voice and music" openLabel="Hide the style, voice and music" keepMounted>
        <div className="flex flex-col gap-5 pt-3">
          <FieldGroup
            title="How the idea comes across"
            description="Fewer words, a fine typeface and a calm pace say luxury without saying it. Bold type and quick cuts say energy."
          >
            <Segmented
              name="inception"
              legend="The idea is"
              defaultValue={board.inception}
              options={[
                {
                  value: "indirect",
                  label: "Shown, not said",
                  hint: "The idea's words stay off screen",
                },
                {
                  value: "direct",
                  label: "Said outright",
                  hint: "The words say the idea",
                },
              ]}
            />
            <Field id="feeling" label="The feeling" hint="For example: calm and assured, or excited.">
              <Input id="feeling" name="feeling" defaultValue={board.feeling ?? ""} maxLength={120} />
            </Field>
            <Segmented
              name="pace"
              legend="Pace"
              defaultValue={board.pace ?? "comfortable"}
              options={options.paces.map((p) => ({
                value: p.id,
                label: p.label,
              }))}
            />
            <Segmented
              name="look"
              legend="Words on screen"
              defaultValue={cues.look ?? "clean"}
              options={options.looks.map((l) => ({
                value: l.id,
                label: l.label,
                hint: `Up to ${l.max_words} words`,
              }))}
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
          </FieldGroup>

          {speaks ? (
            <FieldGroup
              title="The voice-over"
              description="Lines said aloud are read in one voice, at the pace you chose. Leave the voice to us and each new video gets one you have not used lately."
            >
              <VoicePicker
                languages={options.languages}
                voices={options.voices}
                language={narration.language}
                voice={narration.voice ?? null}
              />
            </FieldGroup>
          ) : null}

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
            <input type="hidden" name="captions_asked" value="1" />
            <label className="flex items-start gap-2 text-sm">
              <input type="checkbox" name="captions" defaultChecked={cues.captions ?? true} className="mt-1" />
              <span>
                Captions: the spoken words on screen, in time with the voice
                <span className="block text-[0.8125rem] text-fg-muted">Most people watch without sound. A captions file comes with each size too.</span>
              </span>
            </label>
            <Field id="music_mood" label="Music mood" hint="For example: soft piano, slow.">
              <Input id="music_mood" name="music_mood" defaultValue={cues.music_mood ?? ""} maxLength={120} />
            </Field>
            <TrendingSoundPicker trending={trending} chosen={board.platform_sound ?? null} />
            <Field id="music_version_id" label="Music" hint="A licensed sound from your Media library or the free libraries. Left out when a trending sound is picked.">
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
      </Disclosure>
    </div>
  );
}

/** A sound trending on Instagram, added in Instagram when the Reel is posted. */
export function TrendingSoundPicker({
  trending,
  chosen,
  prefix = "",
}: {
  trending: TrendingSounds;
  chosen: Storyboard["platform_sound"];
  prefix?: string;
}) {
  const listed = trending.sounds.map((x) => ({ value: soundValue(x), label: x.artist ? `${x.title} · ${x.artist}` : x.title }));
  // A sound the plan names that is no longer trending stays a choice.
  if (chosen && !trending.sounds.some((x) => x.audio_id === chosen.audio_id)) {
    listed.unshift({ value: soundValue(chosen), label: chosen.artist ? `${chosen.title} · ${chosen.artist}` : chosen.title });
  }
  return (
    <Field
      id={`${prefix}platform_sound`}
      label="Trending sound on Instagram"
      hint={
        trending.reason ??
        "Added in Instagram when you post the Reel: Instagram's licence covers it there only, so it is not in the video file."
      }
    >
      <Select id={`${prefix}platform_sound`} name="platform_sound" defaultValue={chosen ? soundValue(chosen) : ""} disabled={!listed.length}>
        <option value="">No trending sound</option>
        {listed.map((x) => (
          <option key={x.value} value={x.value}>
            {x.label}
          </option>
        ))}
      </Select>
    </Field>
  );
}

/** The name, the idea, the sizes and the length: all a plan needs to start. `prefix` keeps
 * the ids apart when two forms on one page ask for them. */
export function VideoBasics({
  options,
  title,
  idea,
  target,
  formats,
  prefix = "",
  description = "What it is about and where it goes. That is all a plan needs to start.",
}: {
  options: Pick<VideoOptions, "min_seconds" | "max_seconds">;
  title: string;
  idea: string;
  target: number;
  formats: FormatId[];
  prefix?: string;
  description?: string;
}) {
  return (
    <FieldGroup title="Your video" description={description}>
      <Field id={`${prefix}title`} label="Name">
        <Input id={`${prefix}title`} name="title" defaultValue={title} maxLength={200} required />
      </Field>
      <Field id={`${prefix}idea`} label="The one idea people should leave with" hint="For example: Christmas in Europe feels like a fairy tale.">
        <Input id={`${prefix}idea`} name="idea" defaultValue={idea} maxLength={200} minLength={3} required />
      </Field>
      <fieldset className="flex flex-col gap-2">
        <legend className="text-[0.8125rem] font-medium text-fg">Sizes</legend>
        <div className="flex flex-wrap gap-4">
          {FORMATS.map((f) => (
            <label key={f} className="flex items-start gap-2 text-sm">
              <input type="checkbox" name="formats" value={f} defaultChecked={formats.includes(f)} className="mt-1" />
              <span>
                {FORMAT_LABEL[f]}
                <span className="block text-[0.8125rem] text-fg-muted">{FORMAT_HINT[f]}</span>
              </span>
            </label>
          ))}
        </div>
      </fieldset>
      <Field id={`${prefix}target_seconds`} label="Length in seconds" hint={`${options.min_seconds} to ${options.max_seconds} seconds.`}>
        <Input
          id={`${prefix}target_seconds`}
          name="target_seconds"
          type="number"
          min={options.min_seconds}
          max={options.max_seconds}
          defaultValue={target}
          required
        />
      </Field>
    </FieldGroup>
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

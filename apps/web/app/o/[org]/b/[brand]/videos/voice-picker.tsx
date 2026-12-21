"use client";

import { Field, Select } from "@mos/ui";
import { useState } from "react";

import { type VideoOptions, voiceLabel, voicesFor } from "@/lib/video-maker";

/** The voice-over's language and voice: only voices that speak the chosen language are offered. */
export function VoicePicker({
  languages,
  voices,
  language,
  voice,
}: {
  languages: VideoOptions["languages"];
  voices: VideoOptions["voices"];
  language: string;
  voice: string | null;
}) {
  const [lang, setLang] = useState(language);
  const offered = voicesFor(voices, lang);
  const [chosen, setChosen] = useState(voice && offered.some((v) => v.id === voice) ? voice : "");
  return (
    <div className="grid gap-4 sm:grid-cols-2">
      <Field id="language" label="Language" hint="Write the lines in this language.">
        <Select
          id="language"
          name="language"
          value={lang}
          onChange={(e) => {
            const next = e.target.value;
            setLang(next);
            if (!voicesFor(voices, next).some((v) => v.id === chosen)) setChosen("");
          }}
        >
          {languages.map((l) => (
            <option key={l.id} value={l.id}>
              {l.label}
            </option>
          ))}
        </Select>
      </Field>
      <Field id="voice" label="Voice">
        <Select id="voice" name="voice" value={chosen} onChange={(e) => setChosen(e.target.value)}>
          <option value="">Pick one I have not used lately</option>
          {offered.map((v) => (
            <option key={v.id} value={v.id}>
              {voiceLabel(v, languages)}
            </option>
          ))}
        </Select>
      </Field>
    </div>
  );
}

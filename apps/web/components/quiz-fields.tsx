import { Field, Input, Select, Textarea } from "@mos/ui";

import { MoreFields } from "@/components/more-fields";
import { QUESTIONS_SHOWN, RESULTS_SHOWN, type QuizSlots } from "@/lib/quizzes";

/**
 * The fields of a quiz: its title, the results it can give, and the questions whose answers
 * each lead to one result. The most points wins; a tie goes to the result listed first.
 */
export function QuizFields({ slots }: { slots: QuizSlots }) {
  const resultChoices = slots.results.map((r, i) => ({ key: r.key, label: r.title || `Result ${i + 1}` }));
  const result = (i: number) => {
    const r = slots.results[i]!;
    const n = i + 1;
    return (
      <fieldset key={r.key} className="flex flex-col gap-2 rounded-md border border-border p-3">
        <legend className="px-1 text-sm font-medium">Result {n}</legend>
        <input type="hidden" name={`r${n}_key`} value={r.key} />
        <Field id={`r${n}_title`} label="Name">
          <Input id={`r${n}_title`} name={`r${n}_title`} defaultValue={r.title} maxLength={200} placeholder={n === 1 ? "Beach days" : undefined} />
        </Field>
        <Field id={`r${n}_text`} label="What it says">
          <Textarea id={`r${n}_text`} name={`r${n}_text`} defaultValue={r.text} maxLength={600} rows={2} placeholder={n === 1 ? "Sun, sand and slow mornings. Goa is calling." : undefined} />
        </Field>
        <Field id={`r${n}_link`} label="Link to send them to (optional)">
          <Input id={`r${n}_link`} name={`r${n}_link`} defaultValue={r.link} maxLength={2000} inputMode="url" placeholder="https://yourshop.in/offer" />
        </Field>
      </fieldset>
    );
  };
  const question = (i: number) => {
    const q = slots.questions[i]!;
    const n = i + 1;
    return (
      <fieldset key={`q${n}`} className="flex flex-col gap-2 rounded-md border border-border p-3">
        <legend className="px-1 text-sm font-medium">Question {n}</legend>
        <Field id={`q${n}_text`} label="Question">
          <Input id={`q${n}_text`} name={`q${n}_text`} defaultValue={q.text} maxLength={200} placeholder={n === 1 ? "Your perfect day?" : undefined} />
        </Field>
        {q.answers.map((a, j) => (
          <div key={j} className="grid gap-2 sm:grid-cols-2">
            <Field id={`q${n}_a${j + 1}_text`} label={`Answer ${j + 1}`}>
              <Input id={`q${n}_a${j + 1}_text`} name={`q${n}_a${j + 1}_text`} defaultValue={a.text} maxLength={200} />
            </Field>
            <Field id={`q${n}_a${j + 1}_to`} label="Leads to">
              <Select id={`q${n}_a${j + 1}_to`} name={`q${n}_a${j + 1}_to`} defaultValue={a.to}>
                <option value="">Choose a result</option>
                {resultChoices.map((c) => (
                  <option key={c.key} value={c.key}>
                    {c.label}
                  </option>
                ))}
              </Select>
            </Field>
          </div>
        ))}
      </fieldset>
    );
  };
  const all = (n: number) => Array.from({ length: n }, (_, i) => i);
  return (
    <div className="flex flex-col gap-4">
      <Field id="quiz-title" label="Title">
        <Input id="quiz-title" name="title" defaultValue={slots.title} maxLength={120} placeholder="Which trip suits you?" required />
      </Field>
      <Field id="quiz-intro" label="A line under the title (optional)">
        <Input id="quiz-intro" name="intro" defaultValue={slots.intro} maxLength={500} placeholder="Three questions, one minute." />
      </Field>
      <fieldset className="flex flex-col gap-2">
        <legend className="text-sm font-medium">After the result, ask for</legend>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" name="asks_email" defaultChecked={slots.asksEmail} className="shrink-0" /> Email address
        </label>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" name="asks_phone" defaultChecked={slots.asksPhone} className="shrink-0" /> Phone number (for WhatsApp)
        </label>
      </fieldset>

      <h3 className="font-medium">Results</h3>
      <p className="text-sm text-fg-muted">
        Until you save, the “Leads to” lists call them Result 1, Result 2 and so on.
      </p>
      {all(RESULTS_SHOWN).map(result)}
      <MoreFields label="More results">{all(slots.results.length).slice(RESULTS_SHOWN).map(result)}</MoreFields>

      <h3 className="font-medium">Questions</h3>
      <p className="text-sm text-fg-muted">Each answer leads to one result. The result with the most answers wins; a tie goes to the one listed first.</p>
      {all(QUESTIONS_SHOWN).map(question)}
      <MoreFields label="More questions">{all(slots.questions.length).slice(QUESTIONS_SHOWN).map(question)}</MoreFields>
    </div>
  );
}

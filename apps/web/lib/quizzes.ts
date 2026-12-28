import type { Schemas } from "@mos/api-client";

import { cleanAddress } from "@/lib/tracked-links";

/** Quiz Hook: a short quiz that gives a result and asks for a way to stay in touch. */
export type Quiz = Schemas["QuizOut"];
export type QuizBody = Schemas["QuizIn"];
export type PublicQuiz = Schemas["PublicQuizOut"];
export type QuizResult = Schemas["PublicQuizResultOut"];

/** The form's slots: results first, then questions, each with its answers. */
export const RESULT_SLOTS = 6;
export const QUESTION_SLOTS = 6;
export const ANSWER_SLOTS = 4;
/** Slots open before "More": the rest wait behind one click. */
export const RESULTS_SHOWN = 3;
export const QUESTIONS_SHOWN = 3;
/** Each answer gives its result this many points (the API takes 1 to 5). */
const POINTS = 2;

export type ResultSlot = { key: string; title: string; text: string; link: string };
export type AnswerSlot = { text: string; to: string };
export type QuestionSlot = { text: string; answers: AnswerSlot[] };
export type QuizSlots = {
  title: string;
  intro: string;
  asksEmail: boolean;
  asksPhone: boolean;
  results: ResultSlot[];
  questions: QuestionSlot[];
};

const emptyAnswers = (): AnswerSlot[] => Array.from({ length: ANSWER_SLOTS }, () => ({ text: "", to: "" }));

/** An empty form. */
export function emptySlots(): QuizSlots {
  return {
    title: "",
    intro: "",
    asksEmail: true,
    asksPhone: true,
    results: Array.from({ length: RESULT_SLOTS }, (_, i) => ({ key: `r${i + 1}`, title: "", text: "", link: "" })),
    questions: Array.from({ length: QUESTION_SLOTS }, () => ({ text: "", answers: emptyAnswers() })),
  };
}

/**
 * A ready quiz to change, so a new one starts from real words and not empty boxes. It fits
 * any business: three results that point to what it sells, and three questions.
 */
export function starterSlots(): QuizSlots {
  const slots = emptySlots();
  slots.title = "Which of our picks suits you?";
  slots.intro = "Three questions, one minute.";
  const results = [
    ["Our bestseller", "The one most people love. A safe, happy choice."],
    ["Something new", "You like to be first. Try what just came in."],
    ["Best value", "Smart and sorted: the most for what you spend."],
  ] as const;
  results.forEach(([title, text], i) => Object.assign(slots.results[i]!, { title, text }));
  const questions = [
    ["What matters most to you?", ["Quality", "Something different", "A good price"]],
    ["Who is it for?", ["Me", "A gift", "The whole family"]],
    ["When do you need it?", ["This week", "No rush, surprise me", "When there is a deal"]],
  ] as const;
  questions.forEach(([text, answers], i) => {
    const q = slots.questions[i]!;
    q.text = text;
    answers.forEach((a, j) => Object.assign(q.answers[j]!, { text: a, to: `r${j + 1}` }));
  });
  return slots;
}

/**
 * A saved quiz in the form's slots. Each answer is shown going to the result it gives the
 * most points (the first listed of a tie); saving from the form then gives it to that one only.
 */
export function slotsOf(quiz: Pick<Quiz, "title" | "intro" | "asks_email" | "asks_phone" | "outcomes" | "questions">): QuizSlots {
  const slots = emptySlots();
  slots.title = quiz.title;
  slots.intro = quiz.intro ?? "";
  slots.asksEmail = quiz.asks_email;
  slots.asksPhone = quiz.asks_phone;
  const taken = new Set(quiz.outcomes.map((o) => o.key));
  slots.results = slots.results.map((empty, i) => {
    const o = quiz.outcomes[i];
    if (o) return { key: o.key, title: o.title, text: o.text, link: o.link_url ?? "" };
    let key = empty.key;
    while (taken.has(key)) key = `${key}x`;
    taken.add(key);
    return { ...empty, key };
  });
  slots.questions = slots.questions.map((empty, i) => {
    const q = quiz.questions[i];
    if (!q) return empty;
    const answers = emptyAnswers().map((blank, j) => {
      const a = q.answers[j];
      if (!a) return blank;
      const best = quiz.outcomes.reduce<{ key: string; points: number }>(
        (top, o) => ((a.points[o.key] ?? 0) > top.points ? { key: o.key, points: a.points[o.key] ?? 0 } : top),
        { key: "", points: 0 },
      );
      return { text: a.text, to: best.key };
    });
    return { text: q.text, answers };
  });
  return slots;
}

const field = (form: FormData, name: string): string => String(form.get(name) ?? "").trim();

/** The quiz the form describes, or what to fix first, in plain words. */
export function quizFromForm(form: FormData): { body: QuizBody } | { error: string } {
  const title = field(form, "title");
  if (!title) return { error: "Give the quiz a title, such as “Which trip suits you?”." };
  const asksEmail = form.get("asks_email") === "on";
  const asksPhone = form.get("asks_phone") === "on";
  if (!asksEmail && !asksPhone) return { error: "Ask for an email address, a phone number or both." };
  const outcomes: QuizBody["outcomes"] = [];
  for (let i = 1; i <= RESULT_SLOTS; i += 1) {
    const resultTitle = field(form, `r${i}_title`);
    const text = field(form, `r${i}_text`);
    const linkTyped = field(form, `r${i}_link`);
    if (!resultTitle && !text && !linkTyped) continue;
    if (!resultTitle) return { error: `Result ${i} needs a name.` };
    if (!text) return { error: `Say something about the result “${resultTitle}”.` };
    const link = linkTyped ? cleanAddress(linkTyped) : null;
    if (linkTyped && link === null) return { error: `The link for “${resultTitle}” must be a full web address, such as https://yourshop.in/offer.` };
    outcomes.push({ key: field(form, `r${i}_key`) || `r${i}`, title: resultTitle, text, link_url: link });
  }
  if (outcomes.length < 2) return { error: "Give at least two results, so the quiz has something to choose between." };
  const keys = new Set(outcomes.map((o) => o.key));
  const questions: QuizBody["questions"] = [];
  for (let i = 1; i <= QUESTION_SLOTS; i += 1) {
    const text = field(form, `q${i}_text`);
    const answers: QuizBody["questions"][number]["answers"] = [];
    for (let j = 1; j <= ANSWER_SLOTS; j += 1) {
      const answer = field(form, `q${i}_a${j}_text`);
      const to = field(form, `q${i}_a${j}_to`);
      if (!answer) continue;
      if (!keys.has(to)) return { error: `Choose which result “${answer}” leads to.` };
      answers.push({ key: `a${j}`, text: answer, points: { [to]: POINTS } });
    }
    if (!text && answers.length === 0) continue;
    if (!text) return { error: `Question ${i} has answers but no question.` };
    if (answers.length < 2) return { error: `Give “${text}” at least two answers.` };
    questions.push({ key: `q${i}`, text, answers });
  }
  if (questions.length === 0) return { error: "Ask at least one question." };
  const reached = new Set(questions.flatMap((q) => q.answers.flatMap((a) => Object.keys(a.points))));
  const missing = outcomes.find((o) => !reached.has(o.key));
  if (missing) return { error: `No answer leads to “${missing.title}”. Point an answer to it, or take it out.` };
  return {
    body: { title, intro: field(form, "intro") || null, questions, outcomes, asks_email: asksEmail, asks_phone: asksPhone },
  };
}

export const QUIZ_STATUS_LABEL: Record<Quiz["status"], string> = {
  draft: "Draft",
  live: "Live",
  closed: "Ended",
};

/** "3 of 10 left details" with the share, or null when nobody has finished it yet. */
export function detailsShare(finished: number, left: number): string | null {
  if (finished === 0) return null;
  return `${Math.round((left / finished) * 100)}% left their details`;
}

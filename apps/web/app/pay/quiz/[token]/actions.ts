"use server";

import { redirect } from "next/navigation";

import { type FormState, problemState } from "@/lib/form";
import { readQuiz, sendAnswers, sendDetails } from "@/lib/quiz-page";

const page = (token: string) => `/pay/quiz/${token}`;

/** One answer per question; then the page shows the result. */
export async function answerQuiz(token: string, _prev: FormState, form: FormData): Promise<FormState> {
  const quiz = await readQuiz(token);
  if (!quiz || quiz.status !== "live") return { error: "This quiz has ended." };
  const answers = quiz.questions.map((q) => String(form.get(`q_${q.key}`) ?? ""));
  const missing = quiz.questions.find((q, i) => answers[i] === "");
  if (missing) return { error: `Choose an answer for “${missing.text}”.` };
  const sent = await sendAnswers(token, answers);
  if ("error" in sent) return problemState(sent.error, "That did not go through. Try again.");
  redirect(`${page(token)}?a=${sent.data.answer_token}`);
}

/** The person's details for their result, and the offers boxes they ticked. */
export async function leaveDetails(token: string, answer: string, _prev: FormState, form: FormData): Promise<FormState> {
  const value = (name: string) => String(form.get(name) ?? "").trim() || null;
  const email = value("email");
  const phone = value("phone");
  if (!email && !phone) return { error: "Give an email address or a phone number." };
  const emailOk = form.get("email_ok") === "on";
  const whatsappOk = form.get("whatsapp_ok") === "on";
  if (emailOk && !email) return { error: "Give your email address for offers by email." };
  if (whatsappOk && !phone) return { error: "Give your phone number for offers on WhatsApp." };
  const sent = await sendDetails(token, {
    answer_token: answer,
    name: value("name"),
    email,
    phone,
    email_ok: emailOk,
    whatsapp_ok: whatsappOk,
  });
  if ("error" in sent) {
    return problemState(sent.error, "That did not go through. Try again.", { email: "Email address", phone: "Phone number" });
  }
  redirect(`${page(token)}?a=${answer}&kept=1`);
}

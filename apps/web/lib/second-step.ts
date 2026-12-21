import "server-only";

import { createApiClient, isProblem } from "@mos/api-client";

import { config } from "./config";

/**
 * The app's own second step at sign-in (MOS_SECOND_STEP=own; built in mos.iam.second_step):
 * after the password, emailed code or Google, the person picks how to get a code (their
 * authenticator app, a text or WhatsApp) and types it. Until then the API answers the new
 * session on these routes only.
 */
export type Method = "app" | "sms" | "whatsapp";
export type Channel = "sms" | "whatsapp";

export interface MethodChoice {
  method: Method;
  sentTo: string | null;
}

export interface Methods {
  methods: MethodChoice[];
  channels: Channel[];
}

export class SecondStepProblem extends Error {
  constructor(
    public readonly code: string,
    message: string,
  ) {
    super(message);
  }
}

function client(token: string) {
  return createApiClient(config().apiUrl, token);
}

function problem(error: unknown): SecondStepProblem {
  const code = isProblem(error) ? error.code : "unknown";
  switch (code) {
    case "second_step_code_wrong":
      return new SecondStepProblem(code, "That code isn't right, or it has run out. Check it and try again.");
    case "second_step_too_many":
      return new SecondStepProblem(code, "That's a lot of codes. Wait a few minutes, then try again.");
    case "second_step_not_sent":
      return new SecondStepProblem(code, "We couldn't send the code just now. Try again, or pick another way.");
    case "second_step_method_not_set_up":
      return new SecondStepProblem(code, "That way isn't set up for your account. Pick another one.");
    case "second_step_already_set_up":
      return new SecondStepProblem(code, "You already have a way to get codes. Pick it below.");
    case "validation_error":
      return new SecondStepProblem(code, "Enter the full number with its country code, like +91 98765 43210.");
    default:
      return new SecondStepProblem(code, "That didn't work. Please try again in a minute.");
  }
}

export function secondStepOn(): boolean {
  return config().secondStep === "own";
}

export async function methods(token: string): Promise<Methods> {
  const { data, error } = await client(token).GET("/api/v1/sign-in/second-step");
  if (!data) throw problem(error);
  return {
    methods: data.methods.map((m) => ({ method: m.method, sentTo: m.sent_to ?? null })),
    channels: data.channels,
  };
}

export interface Started {
  challengeId: string;
  sentTo: string | null;
}

export async function start(token: string, method: Method): Promise<Started> {
  const { data, error } = await client(token).POST("/api/v1/sign-in/second-step/start", { body: { method } });
  if (!data) throw problem(error);
  return { challengeId: data.challenge_id, sentTo: data.sent_to ?? null };
}

export async function startFirstPhone(token: string, number: string, channel: Channel): Promise<Started> {
  const { data, error } = await client(token).POST("/api/v1/sign-in/second-step/phone", { body: { number, channel } });
  if (!data) throw problem(error);
  return { challengeId: data.challenge_id, sentTo: data.sent_to ?? null };
}

export async function verify(token: string, challengeId: string, code: string, firstPhone: boolean): Promise<void> {
  const path = firstPhone ? "/api/v1/sign-in/second-step/phone/verify" : "/api/v1/sign-in/second-step/verify";
  const { response, error } = await client(token).POST(path, { body: { challenge_id: challengeId, code } });
  if (response.status !== 204) throw problem(error);
}

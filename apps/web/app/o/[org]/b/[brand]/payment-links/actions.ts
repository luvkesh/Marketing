"use server";

import { isProblem } from "@mos/api-client";
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { api } from "@/lib/api";
import { defaultCurrency } from "@/lib/preferences-server";
import { type FormState, optional, problemState, text } from "@/lib/form";
import { amountProblem, cleanReference, indiaTimeToIso, isFuture, isPlacement, recordedMessage, rupeesToPaise } from "@/lib/payment-links";

const root = (org: string, brand: string) => `/o/${org}/b/${brand}/payment-links`;

/** The UPI ID the brand is paid on (owners, after confirming it is them). */
export async function savePayee(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const upiId = text(form, "upi_id");
  const name = text(form, "payee_name");
  if (!/^[^\s@]+@[^\s@]+$/.test(upiId)) return { error: "A UPI ID looks like name@bank." };
  if (!name) return { error: "Give the name payers will see." };
  const client = await api(root(org, brand));
  const result = await client.PUT("/api/v1/orgs/{org_id}/brands/{brand_id}/payment-payee", {
    params: { path: { org_id: org, brand_id: brand } },
    body: { upi_id: upiId, payee_name: name, merchant: form.get("merchant") === "on" },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  return { ok: `Saved. Payments now go to ${result.data.upi_id}.` };
}

/** A new link; opens it so its QR code and share link are right there. */
export async function makeLink(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const name = text(form, "name");
  const placement = text(form, "placement");
  const amount = text(form, "amount");
  if (!name) return { error: "Say what the link is for." };
  if (!isPlacement(placement)) return { error: "Choose where you will use it." };
  const amountMinor = amount === "" ? null : rupeesToPaise(amount);
  if (amount !== "" && amountMinor === null) {
    return { error: amountProblem(amount, "Give an amount of ₹1 or more, or leave it empty.") ?? "Give an amount of ₹1 or more." };
  }
  const client = await api(root(org, brand));
  // UPI takes rupees only: no link in rupees for a business that works in another currency.
  if ((await defaultCurrency(client, org)) !== "INR") {
    return { error: "Payment links take UPI payments in Indian rupees only, so they cannot be made for a business that works in another currency." };
  }
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/payment-links", {
    params: { path: { org_id: org, brand_id: brand } },
    body: { name, placement, amount_minor: amountMinor, note: optional(form, "note") },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  redirect(`${root(org, brand)}/${result.data.id}`);
}

/** The link's page stops offering payment. */
export async function archiveLink(org: string, brand: string, link: string, _prev: FormState, _form: FormData): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/payment-links/{link_id}/archive", {
    params: { path: { org_id: org, brand_id: brand, link_id: link } },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  revalidatePath(`${root(org, brand)}/${link}`);
  return { ok: "Archived. Its page no longer offers payment." };
}

/** A payment that came by this link: it then counts in Sales and on the Money page. */
export async function recordPayment(org: string, brand: string, link: string, _prev: FormState, form: FormData): Promise<FormState> {
  const amount = text(form, "amount");
  const amountMinor = rupeesToPaise(amount);
  if (amountMinor === null) {
    return { error: amountProblem(amount, "Give the amount paid, ₹1 or more.") ?? "Give the amount paid, ₹1 or more." };
  }
  const paidAt = indiaTimeToIso(text(form, "paid_at"));
  if (paidAt === null) return { error: "Give the date and time it was paid." };
  if (isFuture(paidAt)) return { error: "The payment time can't be in the future." };
  const reference = cleanReference(text(form, "reference"));
  if (reference === null) return { error: "Give the bank's reference number (UTR): 6 to 40 letters and digits." };
  const email = optional(form, "customer_email");
  const phone = optional(form, "customer_phone");
  if (email !== null && !/^[^\s@]+@[^\s@]+$/.test(email)) return { error: "The payer's email address looks like name@example.com. Or leave it empty." };
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/payment-links/{link_id}/payments", {
    params: { path: { org_id: org, brand_id: brand, link_id: link } },
    body: { amount_minor: amountMinor, paid_at: paidAt, reference, customer_email: email, customer_phone: phone },
  });
  // A clock a little ahead of ours: the API's own words name an order's field.
  if (isProblem(result.error) && result.error.code === "invalid_time") {
    return { error: "The payment time can't be in the future." };
  }
  if (isProblem(result.error) && result.error.code === "before_link") {
    return { error: "That time is before this link was made, so the payment did not come by it. Check the date." };
  }
  if (isProblem(result.error) && result.error.code === "invalid_customer") {
    return { error: "The payer's email address or phone number could not be read. Correct it, or leave it empty." };
  }
  if (result.error) return problemState(result.error);
  revalidatePath(`${root(org, brand)}/${link}`);
  revalidatePath(root(org, brand));
  return { ok: recordedMessage(paidAt) };
}

/** Takes a payment entered by mistake out of the totals. */
export async function undoPayment(
  org: string,
  brand: string,
  link: string,
  payment: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const reason = text(form, "reason");
  if (reason.length < 3) return { error: "Say why, in a few words." };
  const client = await api(root(org, brand));
  const result = await client.POST(
    "/api/v1/orgs/{org_id}/brands/{brand_id}/payment-links/{link_id}/payments/{payment_id}/undo",
    { params: { path: { org_id: org, brand_id: brand, link_id: link, payment_id: payment } }, body: { reason } },
  );
  if (result.error) return problemState(result.error);
  revalidatePath(`${root(org, brand)}/${link}`);
  revalidatePath(root(org, brand));
  return { ok: "Undone. It no longer counts." };
}

/** A new webhook secret for the brand's Razorpay account, shown once (owners). */
export async function makeRazorpaySecret(org: string, brand: string, _prev: FormState, _form: FormData): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/payment-provider/secret", {
    params: { path: { org_id: org, brand_id: brand } },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  return {
    ok: result.data.previous_works_until
      ? "New secret made. The old one keeps working for a day, so change it in Razorpay today."
      : "Secret made. Paste it into Razorpay now.",
    reveal: {
      label: "Webhook secret",
      value: result.data.secret,
      hint: "Shown only this once. Paste it as the Secret of the webhook in Razorpay.",
    },
  };
}

/** The Razorpay QR code whose payments count on this link (owners); empty forgets it. */
export async function saveRazorpayQr(org: string, brand: string, link: string, _prev: FormState, form: FormData): Promise<FormState> {
  const qrId = text(form, "qr_id");
  if (qrId !== "" && !/^qr_[A-Za-z0-9]{6,36}$/.test(qrId)) {
    return { error: "A Razorpay QR code id starts with qr_ and then has letters and digits." };
  }
  const client = await api(root(org, brand));
  const result = await client.PUT("/api/v1/orgs/{org_id}/brands/{brand_id}/payment-links/{link_id}/razorpay-qr", {
    params: { path: { org_id: org, brand_id: brand, link_id: link } },
    body: { qr_id: qrId === "" ? null : qrId },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(`${root(org, brand)}/${link}`);
  return { ok: qrId === "" ? "Removed. Payments on that QR code are no longer counted here." : "Saved. Payments on that QR code are now counted here by themselves." };
}

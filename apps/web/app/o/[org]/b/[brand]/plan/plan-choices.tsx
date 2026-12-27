import Link from "next/link";

import type { Schemas } from "@mos/api-client";
import { Badge, Button, Card, Field, InlineAlert, Textarea } from "@mos/ui";

import { ActionForm } from "@/components/action-form";
import { Art } from "@/components/art";
import { count } from "@/lib/numbers";
import {
  BILLING_LABEL,
  declinedNotice,
  lineArt,
  overLimits,
  planButton,
  planLimits,
  planStory,
  requestTitle,
  type PlanChoice,
} from "@/lib/plan-choices";
import { ENTERPRISE, contactEmail, rupees } from "@/lib/site-pricing";
import { dateOnly } from "@/lib/when";

import { askForPlan, withdrawPlanRequest } from "./actions";
import { BillingChoice } from "./billing-choice";

type Choices = Schemas["PlanChoicesOut"];
type Usage = readonly { limit: string; used: number }[];

const gst = (bp: number) => `${bp / 100}%`;

/** The price of a plan on its card: "₹5,999 a month", or "No monthly fee". */
function Price({ plan }: { plan: PlanChoice }) {
  if (plan.price_month_minor === 0) return <p className="text-2xl font-semibold">No monthly fee</p>;
  return (
    <p className="flex items-baseline gap-1.5">
      <span className="text-3xl font-semibold tabular-nums">{rupees(plan.price_month_minor)}</span>
      <span className="text-[0.8125rem] text-fg-muted">a month</span>
    </p>
  );
}

/** One plan's card: picture, price, credits, limits, what it adds, and its button. */
function PlanCard({
  plan,
  plans,
  base,
  canAsk,
  asked,
}: {
  plan: PlanChoice;
  plans: readonly PlanChoice[];
  base: string;
  canAsk: boolean;
  asked: boolean;
}) {
  const story = planStory(plan.key);
  return (
    <Card
      role="group"
      aria-label={plan.name}
      className={`flex flex-col gap-3 ${story.popular && !plan.current ? "ring-2 ring-accent/40" : ""}`}
    >
      <div className="flex items-start justify-between gap-2">
        <h3 className="flex items-center gap-2.5 text-lg font-semibold">
          <Art name={story.icon} size={40} className="size-10 drop-shadow-md" />
          {plan.name}
        </h3>
        {plan.current ? (
          <Badge tone="success">Your plan</Badge>
        ) : asked ? (
          <Badge tone="info">Requested</Badge>
        ) : story.popular ? (
          <Badge tone="accent">Popular</Badge>
        ) : null}
      </div>
      <p className="text-[0.8125rem] text-fg-muted">{story.line}</p>
      <div>
        <Price plan={plan} />
        <p className="text-[0.8125rem] font-medium">
          {plan.credits_month > 0 ? `${count(plan.credits_month)} credits every month` : "Credits from packs you buy"}
        </p>
      </div>
      <ul className="flex flex-1 flex-col gap-2 text-[0.8125rem]">
        <li className="flex items-center gap-2">
          <Art name="users" size={24} small />
          {planLimits(plan)}
        </li>
        {story.adds.map((a) => (
          <li key={a.text} className="flex items-center gap-2">
            <Art name={lineArt(a.icon)} size={24} small />
            {a.text}
          </li>
        ))}
        {!plan.autopilot ? (
          <li className="flex items-center gap-2">
            <Art name="hourglass" size={24} small />
            Work runs when you ask, not on a schedule
          </li>
        ) : null}
      </ul>
      {/* The link scrolls to the form, which opens above the plans: from a lower card nothing would seem to happen. */}
      {plan.current || asked ? null : canAsk ? (
        <Button asChild variant={story.popular ? "primary" : "secondary"} className="w-full">
          <Link href={`${base}?choose=${plan.key}#choose-plan`}>
            {planButton(plan, plans)}
          </Link>
        </Button>
      ) : null}
    </Card>
  );
}

/** The form to send a request for one plan, with monthly or yearly billing and a note. */
function ChooseForm({
  org,
  brand,
  base,
  plan,
  choices,
  usage,
  replaces,
}: {
  org: string;
  brand: string;
  base: string;
  plan: PlanChoice;
  choices: Choices;
  usage: Usage;
  /** The plan of the open request this one would replace. */
  replaces: string | null;
}) {
  const paid = plan.price_month_minor > 0;
  const over = overLimits(plan, usage);
  return (
    <Card
      id="choose-plan"
      role="region"
      aria-label={planButton(plan, choices.plans)}
      // Clear of the sticky top bar when the Choose link scrolls to it.
      className="flex scroll-mt-20 flex-col gap-3 ring-2 ring-accent/40"
    >
      <h3 className="flex items-center gap-2.5 text-lg font-semibold">
        <Art name={planStory(plan.key).icon} size={40} className="size-10 drop-shadow-md" />
        {planButton(plan, choices.plans)}
      </h3>
      <p className="text-[0.8125rem] text-fg-muted">
        Paying online is opening soon. Send this request and we set up {plan.name} with you and send the bill. Your plan
        stays as it is until then.
        {replaces ? ` This replaces your request for ${replaces}.` : ""}
      </p>
      {over.length > 0 ? (
        <InlineAlert tone="warning" title={`You already use more than ${plan.name} allows`}>
          <ul className="list-disc pl-5">
            {over.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
          <p>Nothing you have is removed.</p>
        </InlineAlert>
      ) : null}
      <ActionForm
        action={askForPlan.bind(null, org, brand)}
        submitLabel="Send request"
        pendingLabel="Sending…"
        className="flex flex-col gap-3"
      >
        <input type="hidden" name="plan" value={plan.key} />
        {paid ? (
          <BillingChoice
            monthly={`${BILLING_LABEL.monthly}: ${rupees(plan.price_month_minor)} a month`}
            yearly={`${BILLING_LABEL.yearly}: ${rupees(plan.price_year_minor)} a year`}
            yearlyHint={`Pay for ${choices.yearly_months_charged} months, get 12`}
            monthlyIcon={<Art name="calendar" size={24} small />}
            yearlyIcon={<Art name="gift" size={24} small />}
            gst={gst(choices.gst_basis_points)}
            monthlyWithGst={rupees(plan.price_month_with_gst_minor)}
            yearlyWithGst={rupees(plan.price_year_with_gst_minor)}
          />
        ) : null}
        <Field id="plan-note" label="Anything we should know? (optional)">
          <Textarea id="plan-note" name="note" maxLength={500} rows={2} />
        </Field>
      </ActionForm>
      <Link href={base} scroll={false} className="text-[0.8125rem] text-fg-muted underline-offset-4 hover:underline">
        Not now
      </Link>
    </Card>
  );
}

/**
 * "Change your plan" on Plan & usage: every plan of the price list with its price, and a
 * button to ask for it (owner, 2026-12-22: the upgrade option was missing even for the Super
 * Admin). Until paying online is built, a request goes to the provider, who sets the plan up
 * from the back office.
 */
export function PlanChoices({
  org,
  brand,
  timeZone,
  choices,
  canAsk,
  notAsking,
  choose,
  usage,
}: {
  org: string;
  brand: string;
  /** The business's zone: days are shown on its clock, not the server's (t4-07). */
  timeZone: string;
  choices: Choices;
  canAsk: boolean;
  /** For someone who may not ask: who does (from the rights), or why not here. */
  notAsking: string;
  choose: string | undefined;
  /** What the business uses now (GET /plan's limits), to warn before a smaller plan. */
  usage: Usage;
}) {
  const base = `/o/${org}/b/${brand}/plan`;
  const request = choices.request;
  // Asking again replaces the open request (the API keeps one), so Choose works while one is open.
  const asking = canAsk ? choices.plans.find((p) => p.key === choose && !p.current && p.key !== request?.plan) : undefined;
  const askedFor = request ? choices.plans.find((p) => p.key === request.plan) : undefined;
  const declined =
    !request && choices.declined
      ? declinedNotice(
          choices.declined,
          choices.plans.find((p) => p.key === choices.declined?.plan),
          dateOnly(choices.declined.declined_at, timeZone),
          canAsk,
        )
      : null;
  const contact = contactEmail();
  return (
    <section aria-labelledby="change-plan" className="flex flex-col gap-4">
      <div>
        <h2 id="change-plan" className="flex items-center gap-2.5 text-lg font-semibold">
          <Art name="rocket" size={40} className="size-10 drop-shadow-md" />
          Change your plan
        </h2>
        <p className="text-[0.8125rem] text-fg-muted">
          Prices are in Indian rupees, before {gst(choices.gst_basis_points)} GST, which is added for businesses in
          India. Business outside India? Ask us what you&apos;d pay before you choose.{" "}
          {canAsk
            ? "Pick a plan to send a request; we set it up with you."
            : notAsking}
        </p>
      </div>
      {request ? (
        <InlineAlert
          tone="info"
          title={requestTitle(request, askedFor, dateOnly(request.created_at, timeZone))}
        >
          <p>
            We&apos;ll get in touch to set it up. Your plan stays as it is until then.
            {canAsk ? " Choosing another plan below replaces this request." : ""}
          </p>
          {canAsk ? (
            <div className="mt-2">
              <ActionForm
                action={withdrawPlanRequest.bind(null, org, brand)}
                submitLabel="Take back the request"
                pendingLabel="Taking back…"
                variant="danger-quiet"
              />
            </div>
          ) : null}
        </InlineAlert>
      ) : null}
      {declined ? (
        <InlineAlert tone="warning" title={declined.title}>
          {declined.body}
        </InlineAlert>
      ) : null}
      {asking ? (
        <ChooseForm
          org={org}
          brand={brand}
          base={base}
          plan={asking}
          choices={choices}
          usage={usage}
          replaces={request ? (askedFor?.name ?? request.plan) : null}
        />
      ) : null}
      <div className="grid gap-4 md:grid-cols-2">
        {choices.plans.map((p) => (
          <PlanCard
            key={p.key}
            plan={p}
            plans={choices.plans}
            base={base}
            canAsk={canAsk}
            asked={request?.plan === p.key}
          />
        ))}
        <Card role="group" aria-label={ENTERPRISE.name} className="flex flex-col gap-3 md:col-span-2">
          <h3 className="flex items-center gap-2.5 text-lg font-semibold">
            <Art name="handshake" size={40} className="size-10 drop-shadow-md" />
            {ENTERPRISE.name}
          </h3>
          <p className="text-[0.8125rem] text-fg-muted">{ENTERPRISE.line}</p>
          <ul className="flex flex-col gap-2 text-[0.8125rem] md:flex-row md:flex-wrap md:gap-x-6">
            {ENTERPRISE.adds.map((a) => (
              <li key={a.text} className="flex items-center gap-2">
                <Art name={lineArt(a.icon)} size={24} small />
                {a.text}
              </li>
            ))}
          </ul>
          <Button asChild variant="secondary" className="w-full md:w-fit">
            <a href={`mailto:${contact}?subject=${encodeURIComponent("Enterprise plan")}`}>Contact us</a>
          </Button>
        </Card>
      </div>
    </section>
  );
}

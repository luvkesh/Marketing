import { Check, Plug, User } from "lucide-react";
import Link from "next/link";

import { Art } from "@/components/art";
import { ChannelIcon, hasChannelIcon } from "@/components/channel-icon";
import { ChannelLogo } from "@/components/channel-logo";
import {
  ASK_TO_CONNECT,
  CONNECTION_LABEL,
  type FlowChannel,
  type FlowRow,
  NOT_YET,
  pageLinkLabel,
  STATE_LABEL,
  STEP_INFO,
  type Step,
  STEPS,
  type StepState,
  stepWords,
} from "@/lib/how-it-works";

/**
 * The bird's-eye flow (lib/how-it-works.ts), drawn with the design library's mos-flow-* parts
 * (packages/ui/src/css/flow.css). Pictures first: a dot says its state in words to screen
 * readers and on hover, and an open row says each step in a few words.
 */

export function FlowDot({ state, step }: { state: StepState; step?: Step }) {
  const label = step ? `${STEP_INFO[step].label}: ${STATE_LABEL[state]}` : STATE_LABEL[state];
  return (
    <span className="mos-flow-dot" data-state={state} title={label}>
      {state === "live" ? <Check aria-hidden="true" strokeWidth={3.5} /> : null}
      {state === "practice" ? (
        <svg viewBox="0 0 24 24" aria-hidden="true" fill="currentColor">
          <circle cx="12" cy="12" r="6" />
        </svg>
      ) : null}
      {state === "you" ? <User aria-hidden="true" strokeWidth={3} /> : null}
      {state === "todo" ? <Plug aria-hidden="true" strokeWidth={2.5} /> : null}
      <span className="sr-only">{label}</span>
    </span>
  );
}

/** The eight steps on a dotted road; `small` for the Home card. */
export function FlowRoad({ small = false }: { small?: boolean }) {
  return (
    <ol className="mos-flow-road" data-size={small ? "small" : undefined} aria-label="The eight steps">
      {STEPS.map((step, i) => (
        <li key={step} className="mos-flow-stop">
          <Art name={STEP_INFO[step].art} size={small ? 44 : 88} small={small} eager={i < 4} />
          <span className="mos-flow-stop-label">{STEP_INFO[step].label}</span>
          {small ? null : <span className="mos-flow-stop-hint">{STEP_INFO[step].hint}</span>}
        </li>
      ))}
    </ol>
  );
}

export function FlowKey({ states = ["live", "practice", "you", "todo", "none"] }: { states?: readonly StepState[] }) {
  return (
    <p className="mos-flow-key">
      {states.map((s) => (
        <span key={s}>
          <FlowDot state={s} />
          <span aria-hidden="true">{STATE_LABEL[s]}</span>
        </span>
      ))}
    </p>
  );
}

export function FlowLogo({ channel }: { channel: FlowChannel }) {
  if ("art" in channel.logo) {
    return (
      <span className="mos-flow-logo" data-art={channel.logo.art}>
        <Art name={channel.logo.art} size={38} />
      </span>
    );
  }
  if (!hasChannelIcon(channel.logo.brand)) {
    // A many-coloured logo (Google's G) keeps its own colours, with no tile behind it.
    return (
      <span className="mos-flow-logo" data-art={channel.logo.brand}>
        <ChannelLogo channel={channel.logo.brand} />
      </span>
    );
  }
  return (
    <span className="mos-flow-logo" data-channel={channel.logo.brand}>
      <ChannelIcon channel={channel.logo.brand} />
    </span>
  );
}

function Detail({ row, base, canConnect }: { row: FlowRow; base: string; canConnect: boolean }) {
  const { channel, connection } = row;
  return (
    <div className="mos-flow-detail">
      <ol className="mos-flow-cards">
        {STEPS.map((step, i) => {
          const state = row.steps[i]!;
          return (
            <li key={step} className="mos-flow-card" data-state={state}>
              <FlowDot state={state} />
              <Art name={STEP_INFO[step].art} size={52} />
              <span className="mos-flow-card-label">{STEP_INFO[step].label}</span>
              <span className="mos-flow-card-words">{stepWords(channel, step, state)}</span>
            </li>
          );
        })}
      </ol>
      <div className="mos-flow-golive">
        {connection === "none" || connection === "broken" ? (
          <>
            <Art name="plug" size={36} />
            {canConnect ? (
              <Link className="text-accent hover:underline" href={`${base}/integrations`}>
                {connection === "broken"
                  ? `Reconnect ${channel.name}`
                  : row.realOpen === false
                    ? `Try ${channel.name} with a practice account`
                    : `Connect ${channel.name}`}
              </Link>
            ) : (
              <span>{ASK_TO_CONNECT}</span>
            )}
          </>
        ) : null}
        {channel.toGoLive && connection !== "real" ? (
          <>
            <Art name="key" size={36} />
            <span>To go live: {channel.toGoLive}</span>
          </>
        ) : null}
        <Link className="text-accent hover:underline" href={`${base}/${channel.page}`}>
          {pageLinkLabel(channel)}
        </Link>
      </div>
    </div>
  );
}

/** One row per channel, with this business's own state; `open` names the row shown open. */
export function FlowMap({
  rows,
  base,
  open,
  bare = false,
  canConnect = true,
}: {
  rows: readonly FlowRow[];
  base: string;
  open?: string;
  /** Inside a card already: no glass of its own. */
  bare?: boolean;
  /** Whether the person may connect accounts (integrations.manage); else they are told who can. */
  canConnect?: boolean;
}) {
  return (
    <div className={bare ? "mos-flow-map" : "mos-liquid mos-flow-map"} role="region" aria-label="Every channel, every step">
      {/* Touch screens show no hover titles: a wide map names each picture under it, and a
          narrow one (phones) has a key line of the eight pictures with their names. */}
      <p className="mos-flow-legend" aria-hidden="true">
        {STEPS.map((step) => (
          <span key={step}>
            <Art name={STEP_INFO[step].art} size={20} small />
            {STEP_INFO[step].label}
          </span>
        ))}
      </p>
      <div className="mos-flow-head" aria-hidden="true">
        <span />
        {STEPS.map((step) => (
          <span key={step} className="mos-flow-head-step" title={STEP_INFO[step].label}>
            <Art name={STEP_INFO[step].art} size={32} small />
            <span className="mos-flow-head-label">{STEP_INFO[step].label}</span>
          </span>
        ))}
      </div>
      {rows.map((row) => (
        <details key={row.channel.key} className="mos-flow-row" open={row.channel.key === open} id={`flow-${row.channel.key}`}>
          <summary>
            <span className="mos-flow-channel">
              <FlowLogo channel={row.channel} />
              <span className="mos-flow-channel-name">
                {row.channel.name}
                <small>{CONNECTION_LABEL[row.connection]}</small>
              </span>
            </span>
            {row.steps.map((state, i) => (
              <FlowDot key={STEPS[i]} state={state} step={STEPS[i]} />
            ))}
          </summary>
          <Detail row={row} base={base} canConnect={canConnect} />
        </details>
      ))}
    </div>
  );
}

export function FlowLater() {
  return (
    <p className="mos-flow-later">
      {NOT_YET.map((name) => (
        <span key={name}>{name}</span>
      ))}
      <span>
        <s>TikTok</s> not in India
      </span>
    </p>
  );
}

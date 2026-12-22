"use client";

import { Badge } from "@mos/ui";
import Image from "next/image";
import { useEffect, useRef, useState } from "react";

import { inTickOrder, tickOrder } from "@/lib/tick-order";

export type PictureToPick = {
  id: string;
  title: string;
  src: string;
  /** A badge beside the title ("Practice file: not for posting"). */
  note?: string | null;
  /** Why it cannot be ticked; shown under it. */
  blocked?: string | null;
};

/**
 * Pictures to tick for a post, sent in the order they were ticked: the first one ticked is
 * the first slide, and each ticked picture shows its number.
 *
 * The checkboxes are ordinary ones, so the form still posts them if this never runs (a press
 * before the page is ready): then they go in page order, as before. Once the page is ready
 * the form's `formdata` event, which fires for every way a form's fields are gathered, puts
 * them in tick order.
 */
export function PicksInOrder({
  name,
  pictures,
  max,
  initial = [],
}: {
  name: string;
  pictures: PictureToPick[];
  max?: number | null;
  /** Ticked from the start, in this order (the pictures attached in the box). */
  initial?: string[];
}) {
  const list = useRef<HTMLUListElement>(null);
  const order = useRef<string[]>(initial);
  const [shown, setShown] = useState<string[]>(initial);

  const ticked = () =>
    [...(list.current?.querySelectorAll<HTMLInputElement>("input[type=checkbox]:checked") ?? [])].map((box) => box.value);
  const read = () => {
    order.current = tickOrder(order.current, ticked());
    setShown(order.current);
  };

  useEffect(() => {
    const form = list.current?.closest("form");
    if (!form) return;
    const sort = (event: FormDataEvent) => inTickOrder(event.formData, name, order.current);
    // A form that clears itself after a save unticks every box without a change event.
    const cleared = () => setTimeout(read);
    form.addEventListener("formdata", sort);
    form.addEventListener("reset", cleared);
    return () => {
      form.removeEventListener("formdata", sort);
      form.removeEventListener("reset", cleared);
    };
    // `read` only touches refs and a state setter: it is the same work on every render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [name]);

  return (
    <ul ref={list} className="mos-inspos" onChange={read}>
      {pictures.map((p) => {
        const at = shown.indexOf(p.id);
        // As many as the post takes, and no more: the rest wait until one is unticked.
        const full = max != null && shown.length >= max && at < 0;
        return (
          <li key={p.id}>
            <label className="mos-inspo">
              <Image src={p.src} alt={p.title} width={176} height={176} unoptimized className="aspect-square w-full rounded-xl object-cover" />
              <span className="flex items-center gap-2">
                <input
                  type="checkbox"
                  name={name}
                  value={p.id}
                  defaultChecked={initial.includes(p.id)}
                  disabled={(full || Boolean(p.blocked)) && at < 0}
                />
                <span className="mos-inspo-title">{p.title}</span>
                {at >= 0 ? (
                  <span className="ml-auto" data-testid="pick-number">
                    <Badge tone="info">{at + 1}</Badge>
                  </span>
                ) : null}
              </span>
              {p.note ? (
                <span>
                  <Badge tone="warning">{p.note}</Badge>
                </span>
              ) : null}
              {p.blocked ? <span className="text-[12px] text-fg-muted">{p.blocked}</span> : null}
            </label>
          </li>
        );
      })}
    </ul>
  );
}

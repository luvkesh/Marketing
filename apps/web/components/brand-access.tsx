"use client";

import { type ChoiceOption, OptionTiles, Segmented } from "@mos/ui";
import { type ReactNode, useEffect, useRef, useState } from "react";

/**
 * "All brands" or "only these brands", with the brand tiles shown only for the second choice:
 * a tile ticked under "All brands" did nothing, and a member on all brands looked as if they
 * had none. Posts `brands` ("all" | "some") and one `brand_id` per ticked brand.
 */
export function BrandAccess({
  legend,
  tilesLegend,
  allLabel,
  someLabel,
  allIcon,
  someIcon,
  allowAll,
  defaultAll,
  defaultBrands = [],
  brands,
}: {
  legend: string;
  tilesLegend: string;
  allLabel: string;
  someLabel: string;
  allIcon?: ReactNode;
  someIcon?: ReactNode;
  /** Only people who work on every brand may give every brand. */
  allowAll: boolean;
  defaultAll: boolean;
  defaultBrands?: readonly string[];
  brands: readonly ChoiceOption[];
}) {
  const [scope, setScope] = useState<"all" | "some">(allowAll && defaultAll ? "all" : "some");
  const [ticked, setTicked] = useState<readonly string[]>(defaultBrands);
  // A form reset (after a successful save) puts the DOM back, but the choice lives here: put
  // it back too, or the tiles stay shown under "All brands" and old ticks come back.
  const mark = useRef<HTMLSpanElement>(null);
  const initial = useRef({ scope: allowAll && defaultAll ? ("all" as const) : ("some" as const), ticked: defaultBrands });
  useEffect(() => {
    const form = mark.current?.closest("form");
    if (!form) return;
    const reset = () => {
      setScope(initial.current.scope);
      setTicked(initial.current.ticked);
    };
    form.addEventListener("reset", reset);
    return () => form.removeEventListener("reset", reset);
  }, []);
  return (
    <>
      <span ref={mark} hidden />
      <Segmented
        name="brands"
        legend={legend}
        // Two long labels: both show on a phone, each on its own line (r5-08).
        wrap
        value={scope}
        onValueChange={(value) => setScope(value === "all" ? "all" : "some")}
        options={[
          ...(allowAll ? [{ value: "all", label: allLabel, icon: allIcon }] : []),
          { value: "some", label: someLabel, icon: someIcon },
        ]}
      />
      {scope === "some" ? (
        <OptionTiles
          multiple
          name="brand_id"
          legend={tilesLegend}
          value={ticked}
          onValueChange={(value, checked) =>
            setTicked((now) => (checked ? [...now.filter((v) => v !== value), value] : now.filter((v) => v !== value)))
          }
          options={brands}
        />
      ) : null}
    </>
  );
}

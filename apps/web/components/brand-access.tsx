"use client";

import { type ChoiceOption, OptionTiles, Segmented } from "@mos/ui";
import { type ReactNode, useState } from "react";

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
  return (
    <>
      <Segmented
        name="brands"
        legend={legend}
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

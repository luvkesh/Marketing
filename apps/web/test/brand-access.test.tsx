import { Segmented } from "@mos/ui";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { BrandAccess } from "@/components/brand-access";

const brands = [
  { value: "b1", label: "T1 brand" },
  { value: "b2", label: "Second brand" },
];
const render = (props: Partial<Parameters<typeof BrandAccess>[0]>) =>
  renderToStaticMarkup(
    <BrandAccess
      legend="Brands"
      tilesLegend="Brands to share"
      allLabel="All brands"
      someLabel="Only these brands"
      allowAll
      defaultAll
      brands={brands}
      {...props}
    />,
  );

describe("brand access on Team", () => {
  it("hides the brand tiles while All brands is chosen", () => {
    const html = render({});
    expect(html).not.toContain("T1 brand");
    expect(html).not.toContain('name="brand_id"');
  });

  it("shows the tiles, with the member's brands ticked, for Only these brands", () => {
    const html = render({ defaultAll: false, defaultBrands: ["b2"] });
    expect(html).toContain("T1 brand");
    expect(html.match(/name="brand_id"[^>]*checked/g)?.length ?? 0).toBe(1);
  });

  it("offers only some brands to someone limited to some", () => {
    const html = render({ allowAll: false });
    expect(html).not.toContain("All brands");
    expect(html).toContain("T1 brand");
  });
});

describe("Segmented hints", () => {
  it("shows an option's hint beside its own label", () => {
    const html = renderToStaticMarkup(
      <Segmented
        name="billing"
        legend="Billing"
        defaultValue="monthly"
        options={[
          { value: "monthly", label: "Monthly" },
          { value: "yearly", label: "Yearly", hint: "Pay for 10 months, get 12" },
        ]}
      />,
    );
    expect(html).toContain("Pay for 10 months, get 12");
    expect(html).toMatch(/aria-describedby="[^"]+-1-hint"/);
  });
});

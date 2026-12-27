"use client";

import { Segmented } from "@mos/ui";
import { type ReactNode, useState } from "react";

/**
 * Monthly or yearly for a paid plan, with the price with GST for the billing chosen (it said
 * the monthly price with Yearly picked). Amounts come formatted from the page.
 */
export function BillingChoice({
  monthly,
  yearly,
  yearlyHint,
  monthlyIcon,
  yearlyIcon,
  gst,
  monthlyWithGst,
  yearlyWithGst,
}: {
  monthly: string;
  yearly: string;
  yearlyHint: string;
  monthlyIcon?: ReactNode;
  yearlyIcon?: ReactNode;
  /** "18%". */
  gst: string;
  monthlyWithGst: string;
  yearlyWithGst: string;
}) {
  const [billing, setBilling] = useState<"monthly" | "yearly">("monthly");
  return (
    <>
      <Segmented
        name="billing"
        legend="How you'd like to pay"
        value={billing}
        onValueChange={(v) => setBilling(v === "yearly" ? "yearly" : "monthly")}
        options={[
          { value: "monthly", label: monthly, icon: monthlyIcon },
          { value: "yearly", label: yearly, hint: yearlyHint, icon: yearlyIcon },
        ]}
      />
      <p className="text-[0.8125rem] text-fg-muted">
        Prices are before {gst} GST:{" "}
        {billing === "yearly" ? `${yearlyWithGst} a year with GST.` : `${monthlyWithGst} a month with GST.`}
      </p>
    </>
  );
}

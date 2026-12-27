import { cva, type VariantProps } from "class-variance-authority";
import { Slot } from "radix-ui";
import type { ButtonHTMLAttributes } from "react";

import { cn } from "./cn";

/**
 * Buttons after shadcn/ui's (MIT, see THIRD_PARTY_NOTICES.md), on our tokens. Colour
 * and shadow ease in over 150 ms; a press nudges the button down a pixel.
 */
const buttonBase = cva(
  [
    "inline-flex shrink-0 items-center justify-center gap-2 whitespace-nowrap rounded-full font-medium",
    "transition-[color,background-color,border-color,box-shadow,transform] duration-150 ease-soft",
    "active:translate-y-px disabled:pointer-events-none disabled:opacity-50",
    "focus-visible:outline-none focus-visible:ring-[3px] focus-visible:ring-focus/40",
    "[&_svg]:pointer-events-none [&_svg]:shrink-0 [&_svg:not([class*='size-'])]:size-4",
  ],
  {
    variants: {
      variant: {
        primary: "bg-accent-fill text-white shadow-xs hover:bg-accent-fill-hover",
        secondary:
          "border border-border bg-surface-raised text-fg shadow-xs hover:border-fg-muted/40 hover:bg-surface-muted",
        ghost: "text-fg hover:bg-surface-muted",
        danger: "bg-danger text-danger-fg shadow-xs hover:opacity-90",
        // A quieter danger action set apart from the main one (Team: remove someone).
        "danger-quiet": "border border-danger/35 bg-transparent text-danger hover:bg-danger/10",
        link: "rounded-sm text-accent underline-offset-4 hover:underline",
      },
      size: {
        // Touch screens (tablets, phones) get a taller small button and icon button, so a
        // finger finds it; mouse and trackpad keep the compact size.
        sm: "h-8 px-3.5 text-[13px] pointer-coarse:h-10",
        md: "h-10 px-5 text-[14px]",
        lg: "h-12 px-6 text-[15px]",
        icon: "size-10",
        "icon-sm": "size-8 pointer-coarse:size-10",
      },
      // Text someone else wrote (a business's link names on its link page) can be of any
      // length: it wraps inside the button, which grows taller, instead of running off it.
      wrap: {
        true: "h-auto pointer-coarse:h-auto min-h-10 shrink whitespace-normal py-2 text-center [overflow-wrap:anywhere]",
        false: "",
      },
    },
    // A link-style button sits in running text: no box height or padding.
    compoundVariants: [{ variant: "link", className: "h-auto px-0 shadow-none" }],
    defaultVariants: { variant: "primary", size: "md", wrap: false },
  },
);

/**
 * The classes of a button. A wrapping button's own height and white-space replace the
 * size's fixed ones (merged, so the order of the CSS does not decide).
 */
export function buttonVariants(props?: Parameters<typeof buttonBase>[0]): string {
  return props?.wrap ? cn(buttonBase(props)) : buttonBase(props);
}

export interface ButtonProps
  extends ButtonHTMLAttributes<HTMLButtonElement>,
    VariantProps<typeof buttonVariants> {
  /** Render the child element (e.g. a link) with button styling. */
  asChild?: boolean;
}

export function Button({ variant, size, wrap, asChild = false, className, ...props }: ButtonProps) {
  const Component = asChild ? Slot.Root : "button";
  return (
    <Component
      data-slot="button"
      className={cn(buttonVariants({ variant, size, wrap }), className)}
      {...props}
    />
  );
}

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
    // A label too long for its card (400% zoom, larger text) wraps and the button grows taller,
    // instead of running out of the card and making the page scroll sideways.
    "inline-flex max-w-full shrink-0 items-center justify-center gap-2 rounded-full text-center font-medium",
    "transition-[color,background-color,border-color,box-shadow,transform] duration-150 ease-soft",
    "active:translate-y-px disabled:pointer-events-none disabled:opacity-50",
    // A form's button while it saves: aria-disabled, not disabled, so keyboard focus stays on
    // it (a disabled button drops focus to the page). The form ignores presses meanwhile.
    "aria-disabled:cursor-progress aria-disabled:opacity-50",
    // Focus is a solid 2px outline, as everywhere else: a box-shadow ring was erased by the filled
    // button's own shadow (styles.css) and is dropped in forced colours.
    "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus",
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
        sm: "min-h-8 px-3.5 py-1 text-[0.8125rem] pointer-coarse:min-h-10",
        md: "min-h-10 px-5 py-1.5 text-[0.875rem]",
        lg: "min-h-12 px-6 py-2 text-[0.9375rem]",
        icon: "size-10 whitespace-nowrap",
        "icon-sm": "size-8 whitespace-nowrap pointer-coarse:size-10",
      },
      // Text someone else wrote (a business's link names on its link page) can be of any
      // length: it wraps inside the button, which grows taller, instead of running off it.
      wrap: {
        true: "h-auto pointer-coarse:h-auto min-h-10 shrink whitespace-normal py-2 text-center [overflow-wrap:anywhere]",
        false: "",
      },
    },
    // A link-style button sits in running text: no box height or padding.
    compoundVariants: [{ variant: "link", className: "min-h-0 px-0 py-0 shadow-none" }],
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

import Image from "next/image";

import { type ArtName, artSrc } from "@/lib/art";

/**
 * One gold-on-emerald icon (public/art/icons, see lib/art.ts). Decorative: alt="" and hidden
 * from screen readers, so the words next to it always carry the meaning. The files are small
 * SVG, sharp at any size, so they skip the image optimizer.
 */
export function Art({
  name,
  size,
  className,
  eager = false,
}: {
  name: ArtName;
  /** Shown size in CSS pixels (square). */
  size: number;
  className?: string;
  /** Load at once (above the fold) rather than when scrolled into view. */
  eager?: boolean;
}) {
  return (
    <Image
      src={artSrc(name)}
      alt=""
      aria-hidden="true"
      width={size}
      height={size}
      unoptimized
      loading={eager ? "eager" : "lazy"}
      draggable={false}
      className={className}
      data-art={name}
    />
  );
}

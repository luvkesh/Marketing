import Image from "next/image";

import { type ArtName, artSrc } from "@/lib/art";

/**
 * One gold and emerald 3D icon (public/art/icons, see lib/art.ts). Decorative: alt="" and
 * hidden from screen readers, so the words next to it always carry the meaning. The files are
 * already small WebP, so they skip the image optimizer; `small` picks the 64 px menu size.
 */
export function Art({
  name,
  size,
  small = false,
  className,
  eager = false,
}: {
  name: ArtName;
  /** Shown size in CSS pixels (square). */
  size: number;
  small?: boolean;
  className?: string;
  /** Load at once (above the fold) rather than when scrolled into view. */
  eager?: boolean;
}) {
  return (
    <Image
      src={artSrc(name, small)}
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

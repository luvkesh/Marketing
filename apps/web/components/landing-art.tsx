import Image from "next/image";

/**
 * The landing page's 3D icons (public/art/icons). The animated window illustrations that lived
 * here (plan, create, publish, ads, results, controls) stopped being used when PR 433 rewrote the
 * landing page as a shorter story, so they were removed with their raw colours.
 */

export function Icon3D({ name, size = 64, className = "" }: { name: string; size?: number; className?: string }) {
  return (
    <Image
      src={`/art/icons/${name}.webp`}
      alt=""
      width={size}
      height={size}
      unoptimized
      loading="lazy"
      className={`sg-3d ${className}`}
      aria-hidden="true"
    />
  );
}

import { useId } from "react";

import { INSTAGRAM_GRADIENT, channelBrand } from "@/lib/channel-brands";

/**
 * A channel's official logo in its brand colour (lib/channel-brands.ts). Draws nothing for a
 * channel that has no brand, such as "Website" or "Email", so callers can fall back to their
 * own picture. The logo is decoration beside the channel's name: it is hidden from screen
 * readers unless `title` is given.
 */
export function ChannelLogo({
  channel,
  size = 20,
  className,
  title,
}: {
  channel: string;
  size?: number;
  className?: string;
  title?: string;
}) {
  const id = useId();
  const brand = channelBrand(channel);
  if (!brand) return null;
  const gradient = brand.key === "instagram";
  const black = brand.color === "#000000";
  return (
    <svg
      viewBox="0 0 24 24"
      width={size}
      height={size}
      className={className}
      role={title ? "img" : undefined}
      aria-label={title}
      aria-hidden={title ? undefined : true}
      style={{ flex: "none" }}
    >
      {gradient ? (
        <defs>
          <linearGradient id={id} x1="0" y1="1" x2="1" y2="0">
            {INSTAGRAM_GRADIENT.map((color, i) => (
              <stop key={color} offset={i / (INSTAGRAM_GRADIENT.length - 1)} stopColor={color} />
            ))}
          </linearGradient>
        </defs>
      ) : null}
      {brand.disc ? <circle cx="12" cy="12" r="10.4" fill={brand.disc} /> : null}
      {brand.under ? <path d={brand.under} fill={brand.color} /> : null}
      {brand.layers ? (
        <g transform="scale(0.5)">
          {brand.layers.map((l) => (
            <path key={l.fill} d={l.d} fill={l.fill} />
          ))}
        </g>
      ) : (
        <path
          d={brand.path}
          fill={brand.fill ?? (gradient ? `url(#${id})` : black ? "currentColor" : brand.color)}
          stroke={brand.outline}
          strokeWidth={brand.outline ? 1.1 : undefined}
          strokeLinejoin="round"
        />
      )}
      {brand.over ? <path d={brand.over} fill="#ffffff" /> : null}
    </svg>
  );
}

/** Whether a channel has an official logo here. */
export function hasChannelLogo(channel: string): boolean {
  return channelBrand(channel) !== null;
}

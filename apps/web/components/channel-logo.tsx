import { Globe, Mail, Megaphone, Plus } from "lucide-react";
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
  tile = false,
}: {
  channel: string;
  size?: number;
  className?: string;
  title?: string;
  /** The logo in white on a rounded square of the brand's colour (library part mos-brand-tile). */
  tile?: boolean;
}) {
  const id = useId();
  const brand = channelBrand(channel);
  if (!brand) return null;
  if (tile) return <BrandTile brand={brand} id={id} size={size} className={className} title={title} />;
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

/** Tile colours: the brand's own, a gradient for Instagram, white for Google's four colours. */
function BrandTile({
  brand,
  id,
  size,
  className,
  title,
}: {
  brand: NonNullable<ReturnType<typeof channelBrand>>;
  id: string;
  size: number;
  className?: string;
  title?: string;
}) {
  const instagram = brand.key === "instagram";
  const google = Boolean(brand.layers);
  const edge = google || brand.color === "#000000";
  const background = instagram
    ? `linear-gradient(45deg, ${INSTAGRAM_GRADIENT.join(", ")})`
    : google
      ? "#ffffff"
      : brand.color;
  return (
    <span
      className={["mos-brand-tile", edge ? "mos-brand-tile-edge" : "", className].filter(Boolean).join(" ")}
      role={title ? "img" : undefined}
      aria-label={title}
      aria-hidden={title ? undefined : true}
      style={{ width: size, height: size, "--mos-tile": background } as React.CSSProperties}
    >
      <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
        {google && brand.layers ? (
          <g transform="scale(0.5)">
            {brand.layers.map((l) => (
              <path key={`${id}-${l.fill}`} d={l.d} fill={l.fill} />
            ))}
          </g>
        ) : (
          <path
            d={brand.path}
            fill="#ffffff"
            stroke={brand.outline}
            strokeWidth={brand.outline ? 1.1 : undefined}
            strokeLinejoin="round"
          />
        )}
      </svg>
    </span>
  );
}

/** A tile for a channel with no brand of its own, drawn like the brand tiles. */
export function PlainTile({
  kind,
  size = 20,
  className,
}: {
  kind: "web" | "mail" | "ads" | "more";
  size?: number;
  className?: string;
}) {
  const Icon = kind === "web" ? Globe : kind === "mail" ? Mail : kind === "ads" ? Megaphone : Plus;
  return (
    <span
      className={["mos-brand-tile", `mos-brand-tile-${kind}`, className].filter(Boolean).join(" ")}
      aria-hidden="true"
      style={{ width: size, height: size }}
    >
      <Icon strokeWidth={2.2} />
    </span>
  );
}

/** The plain tile a channel without a brand of its own gets. */
function plainKind(channel: string): "web" | "mail" | "ads" | "more" {
  if (channel === "email") return "mail";
  if (channel === "website" || channel === "blog") return "web";
  if (channel.includes("ads")) return "ads";
  return "more";
}

/**
 * Any channel as an app-style tile (library part mos-brand-tile): its official logo in white on
 * its brand colour, or a plain picture for the website, email and the rest. Decorative unless
 * `title` is given, since the channel's name is written or spoken beside it.
 */
export function ChannelTile({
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
  if (hasChannelLogo(channel)) return <ChannelLogo channel={channel} size={size} className={className} title={title} tile />;
  return <PlainTile kind={plainKind(channel)} size={size} className={className} />;
}

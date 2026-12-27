"use client";

import { ImageOff } from "lucide-react";
import { useState } from "react";

/**
 * A free library's preview, from the library's own address. One that cannot load (an
 * expired link, a blocked network) says so instead of showing the browser's broken image.
 */
export function StockPreview({ src, alt }: { src: string; alt: string }) {
  const [failed, setFailed] = useState(false);
  if (failed) {
    return (
      <p className="grid h-full place-items-center gap-1 px-4 text-center text-[0.8125rem] text-fg-muted">
        <ImageOff aria-hidden="true" className="size-6" />
        Preview not available
      </p>
    );
  }
  return (
    // eslint-disable-next-line @next/next/no-img-element -- the library's own address, shown as it is (Unsplash and Pixabay ask for this)
    <img
      src={src}
      alt={alt}
      loading="lazy"
      referrerPolicy="no-referrer"
      className="absolute inset-0 h-full w-full object-cover"
      onError={() => setFailed(true)}
      // A preview that failed before the page's scripts were ready fired its error unseen.
      ref={(img) => {
        if (img?.complete && img.naturalWidth === 0) setFailed(true);
      }}
    />
  );
}

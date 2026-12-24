"use client";

import { Pause, Play } from "lucide-react";
import { useTranslations } from "next-intl";
import { useRef, useState } from "react";
import { preload } from "react-dom";

const POSTER = "/media/hero-site.webp";

/** Shows the still until asked to play; the film itself costs nothing before that. */
export function SiteFilm() {
  const t = useTranslations("hero");
  const video = useRef<HTMLVideoElement>(null);
  const [playing, setPlaying] = useState(false);
  // Browsers find a video poster late. This is the page's largest image.
  preload(POSTER, { as: "image", fetchPriority: "high" });

  const toggle = () => {
    const element = video.current;
    if (!element) return;
    // A failed load leaves the poster in place, which is the right fallback.
    if (element.paused) element.play().catch(() => setPlaying(false));
    else element.pause();
  };

  return (
    <>
      <video
        ref={video}
        width={1186}
        height={698}
        poster={POSTER}
        preload="none"
        playsInline
        muted
        aria-label={t("photoAlt")}
        onPlay={() => setPlaying(true)}
        onPause={() => setPlaying(false)}
        onEnded={(event) => {
          setPlaying(false);
          event.currentTarget.load();
        }}
        className="absolute inset-0 size-full object-cover"
      >
        <source src="/media/site-film.mp4" type="video/mp4" />
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={POSTER} alt={t("photoAlt")} width={1186} height={698} />
      </video>
      <button
        type="button"
        data-surface="slate"
        onClick={toggle}
        className="glass-slate eyebrow absolute left-4 top-4 inline-flex min-h-11 items-center gap-2 rounded-full px-4"
      >
        {playing ? (
          <Pause aria-hidden="true" size={14} fill="currentColor" />
        ) : (
          <Play aria-hidden="true" size={14} fill="currentColor" />
        )}
        {playing ? t("filmPause") : t("filmPlay")}
      </button>
    </>
  );
}

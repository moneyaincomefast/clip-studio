import { Check, Copy, Languages, Loader2, RefreshCw } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import {
  api,
  type AspectRatio,
  type AudioCleanup,
  type Clip,
  type PlatformMetadata,
  type Theme,
} from "@/api/client";
import { Button, buttonVariants } from "@/components/ui/button";
import { cn } from "@/lib/utils";

const TABS = ["preview", "trim", "captions", "thumbnails", "metadata", "translate"] as const;
type Tab = (typeof TABS)[number];

const LANGUAGES: Record<string, string> = {
  es: "Spanish", pt: "Portuguese", fr: "French", de: "German", it: "Italian",
  hi: "Hindi", ar: "Arabic", zh: "Chinese", ja: "Japanese", ko: "Korean",
  ru: "Russian", tr: "Turkish", id: "Indonesian", nl: "Dutch",
};

export function ClipDetail({
  clip,
  sourceUrl = "",
  onChanged,
}: {
  clip: Clip;
  sourceUrl?: string;
  onChanged: () => void;
}) {
  const [tab, setTab] = useState<Tab>("preview");

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-1 border-b pb-2">
        {TABS.map((t) => (
          <button
            key={t}
            onClick={() => setTab(t)}
            className={cn(
              "rounded-md px-3 py-1.5 text-sm capitalize transition-colors",
              tab === t ? "bg-primary text-primary-foreground" : "hover:bg-accent",
            )}
          >
            {t}
          </button>
        ))}
      </div>

      {tab === "preview" && (
        <PreviewTab clip={clip} sourceUrl={sourceUrl} onChanged={onChanged} />
      )}

      {tab === "trim" && <TrimTab clip={clip} onChanged={onChanged} />}
      {tab === "captions" && <CaptionsTab clip={clip} onChanged={onChanged} />}
      {tab === "thumbnails" && <ThumbnailsTab clip={clip} onChanged={onChanged} />}
      {tab === "metadata" && <MetadataTab clip={clip} />}
      {tab === "translate" && <TranslateTab clip={clip} onChanged={onChanged} />}
    </div>
  );
}

const RATIOS: AspectRatio[] = ["9:16", "1:1", "16:9"];

/** Rendered-export player plus instant client-side aspect-ratio preview:
 * picking another ratio composites the source segment over a CSS-blurred
 * cover copy — no server work until Apply triggers the real re-render. */
function PreviewTab({
  clip,
  sourceUrl,
  onChanged,
}: {
  clip: Clip;
  sourceUrl: string;
  onChanged: () => void;
}) {
  const renderedRatio = ((clip.artifacts["aspect_ratio"] as string) ?? "9:16") as AspectRatio;
  const [ratio, setRatio] = useState<AspectRatio>(renderedRatio);
  const [applying, setApplying] = useState(false);
  const fg = useRef<HTMLVideoElement>(null);
  const bg = useRef<HTMLVideoElement>(null);
  const mainExport = clip.exports.find((e) => e.url);
  const canPreviewLive = sourceUrl !== "";

  const sync = (action?: "play" | "pause") => {
    if (!fg.current || !bg.current) return;
    bg.current.currentTime = fg.current.currentTime;
    if (action === "play") void bg.current.play().catch(() => {});
    if (action === "pause") bg.current.pause();
  };

  const clipSrc = `${sourceUrl}#t=${clip.start_s.toFixed(2)},${clip.end_s.toFixed(2)}`;

  const apply = async () => {
    setApplying(true);
    try {
      await api.rerender(clip.id, { aspect_ratio: ratio });
      onChanged();
    } finally {
      setApplying(false);
    }
  };

  return (
    <div className="space-y-3">
      {canPreviewLive && (
        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center gap-1 rounded-lg border bg-muted/40 p-1">
            {RATIOS.map((r) => (
              <button
                key={r}
                type="button"
                onClick={() => setRatio(r)}
                className={cn(
                  "rounded-md px-3 py-1 text-sm font-medium transition-colors",
                  ratio === r
                    ? "bg-background text-foreground shadow-sm"
                    : "text-muted-foreground hover:text-foreground",
                )}
              >
                {r}
                {r === renderedRatio && " ✓"}
              </button>
            ))}
          </div>
          {ratio !== renderedRatio && (
            <Button size="sm" onClick={() => void apply()} disabled={applying}>
              {applying ? <Loader2 className="size-4 animate-spin" /> : <RefreshCw className="size-4" />}
              Render in {ratio}
            </Button>
          )}
        </div>
      )}

      <div className="flex justify-center">
        {ratio === renderedRatio ? (
          mainExport?.url ? (
            <video
              src={mainExport.url}
              controls
              className="max-h-[480px] rounded-lg border"
              style={{ aspectRatio: renderedRatio.replace(":", "/") }}
            />
          ) : (
            <p className="py-10 text-sm text-muted-foreground">
              {clip.status === "rendering" ? "Rendering…" : "No export yet."}
            </p>
          )
        ) : (
          <div
            className="relative max-h-[480px] w-full max-w-full overflow-hidden rounded-lg border bg-black"
            style={{ aspectRatio: ratio.replace(":", "/"), maxWidth: ratio === "9:16" ? 270 : 480 }}
          >
            <video
              ref={bg}
              src={clipSrc}
              muted
              playsInline
              preload="metadata"
              aria-hidden
              className="absolute inset-0 size-full object-cover opacity-90 blur-xl brightness-[0.8] saturate-[0.85]"
            />
            <video
              ref={fg}
              src={clipSrc}
              controls
              playsInline
              className="absolute inset-0 size-full object-contain"
              onPlay={() => sync("play")}
              onPause={() => sync("pause")}
              onSeeked={() => sync()}
              onTimeUpdate={(e) => {
                const el = e.currentTarget;
                if (el.currentTime >= clip.end_s) {
                  el.pause();
                  el.currentTime = clip.start_s;
                  sync("pause");
                }
              }}
            />
          </div>
        )}
      </div>
      {canPreviewLive && ratio !== renderedRatio && (
        <p className="text-center text-xs text-muted-foreground">
          Instant preview from the source video — “Render in {ratio}” makes it permanent.
        </p>
      )}
    </div>
  );
}

function TrimTab({ clip, onChanged }: { clip: Clip; onChanged: () => void }) {
  const [start, setStart] = useState(clip.start_s);
  const [end, setEnd] = useState(clip.end_s);
  const [busy, setBusy] = useState(false);

  const duration = Math.max(0, end - start);
  const valid = end - start >= 3 && start >= 0;

  const nudge = (which: "start" | "end", delta: number) => {
    if (which === "start") setStart((s) => Math.max(0, Math.round((s + delta) * 10) / 10));
    else setEnd((e) => Math.max(0, Math.round((e + delta) * 10) / 10));
  };

  const apply = async () => {
    setBusy(true);
    try {
      await api.rerender(clip.id, { keep_segments: [{ s: start, e: end }] });
      onChanged();
    } finally {
      setBusy(false);
    }
  };

  const Stepper = ({ which, value }: { which: "start" | "end"; value: number }) => (
    <div className="flex items-center gap-1.5">
      <Button size="sm" variant="outline" onClick={() => nudge(which, -5)}>
        −5s
      </Button>
      <Button size="sm" variant="outline" onClick={() => nudge(which, -1)}>
        −1s
      </Button>
      <input
        type="number"
        step="0.1"
        min="0"
        value={value}
        onChange={(e) => {
          const v = parseFloat(e.target.value);
          if (!Number.isNaN(v)) (which === "start" ? setStart : setEnd)(v);
        }}
        className="h-8 w-24 rounded-md border border-input bg-background px-2 text-center text-sm tabular-nums"
      />
      <Button size="sm" variant="outline" onClick={() => nudge(which, 1)}>
        +1s
      </Button>
      <Button size="sm" variant="outline" onClick={() => nudge(which, 5)}>
        +5s
      </Button>
    </div>
  );

  return (
    <div className="space-y-5">
      <p className="text-sm text-muted-foreground">
        Move the start and end points (seconds in the original video) to make the clip longer or
        shorter, then re-render. Extending pulls in more of the source around the clip.
      </p>
      <div className="space-y-3">
        <div className="flex flex-wrap items-center gap-3">
          <span className="w-12 text-sm font-medium">Start</span>
          <Stepper which="start" value={start} />
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <span className="w-12 text-sm font-medium">End</span>
          <Stepper which="end" value={end} />
        </div>
      </div>
      <div className="flex items-center gap-4">
        <Button onClick={() => void apply()} disabled={busy || !valid || clip.status === "rendering"}>
          {busy ? <Loader2 className="size-4 animate-spin" /> : <RefreshCw className="size-4" />}
          Apply trim & re-render
        </Button>
        <span className="text-sm tabular-nums text-muted-foreground">
          New length: {duration.toFixed(1)}s
        </span>
        {!valid && <span className="text-sm text-destructive">Clip must be at least 3s.</span>}
      </div>
    </div>
  );
}

const RATIO_OPTIONS = ["9:16", "1:1", "16:9"] as const;
const BACKGROUND_OPTIONS = [
  { value: "blur", label: "Blurred background" },
  { value: "black", label: "Black background" },
] as const;
const AUDIO_OPTIONS: { value: AudioCleanup; label: string }[] = [
  { value: "standard", label: "Standard" },
  { value: "voice", label: "Dialogue only" },
];

function CaptionsTab({ clip, onChanged }: { clip: Clip; onChanged: () => void }) {
  const [themes, setThemes] = useState<Theme[]>([]);
  const [theme, setTheme] = useState<string>(
    (clip.artifacts["captions_theme"] as string) ?? "bold-pop",
  );
  const [captions, setCaptions] = useState(clip.artifacts["captions_burned"] !== false);
  const [zooms, setZooms] = useState(clip.artifacts["zooms_rendered"] !== false);
  const [ratio, setRatio] = useState<string>(
    (clip.artifacts["aspect_ratio"] as string) ?? "9:16",
  );
  const [bg, setBg] = useState<string>((clip.artifacts["background"] as string) ?? "blur");
  const [backgroundBlur, setBackgroundBlur] = useState<number>(
    Number(clip.artifacts["background_blur"] ?? 50),
  );
  const [audioCleanup, setAudioCleanup] = useState<AudioCleanup>(
    clip.artifacts["audio_cleanup"] === "voice" ? "voice" : "standard",
  );
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api.themes().then(setThemes).catch(() => {});
  }, []);

  const rerender = async () => {
    setBusy(true);
    try {
      await api.rerender(clip.id, {
        caption_theme: theme,
        captions,
        zooms,
        aspect_ratio: ratio,
        background: bg,
        background_blur: backgroundBlur,
        audio_cleanup: audioCleanup,
        enhance_audio: audioCleanup !== "off",
      });
      onChanged();
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-4">
      <div className="grid gap-2 sm:grid-cols-3">
        {themes.map((t) => (
          <button
            key={t.name}
            onClick={() => setTheme(t.name)}
            className={cn(
              "rounded-lg border p-3 text-left transition-colors",
              theme === t.name ? "border-primary ring-1 ring-primary" : "hover:bg-accent",
            )}
          >
            <div
              className="rounded bg-neutral-900 px-2 py-3 text-center font-bold"
              style={{ color: t.text_color }}
            >
              {t.uppercase ? "WORD BY " : "Word by "}
              <span style={{ color: t.highlight_color }}>
                {t.uppercase ? "WORD" : "word"}
              </span>
            </div>
            <p className="mt-2 text-xs text-muted-foreground">{t.name}</p>
          </button>
        ))}
      </div>
      <div className="flex flex-wrap items-center gap-4 text-sm">
        <label className="flex items-center gap-2">
          Ratio
          <select
            value={ratio}
            onChange={(e) => setRatio(e.target.value)}
            className="h-8 rounded-md border border-input bg-background px-2 text-sm"
          >
            {RATIO_OPTIONS.map((r) => (
              <option key={r} value={r}>
                {r}
              </option>
            ))}
          </select>
        </label>
        <label className="flex items-center gap-2">
          Background
          <select
            value={bg}
            onChange={(e) => setBg(e.target.value)}
            className="h-8 rounded-md border border-input bg-background px-2 text-sm"
          >
            {BACKGROUND_OPTIONS.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
        </label>
        {bg === "blur" && (
          <label className="flex min-w-52 items-center gap-2">
            Blur
            <input
              type="range"
              min="0"
              max="100"
              value={backgroundBlur}
              onChange={(e) => setBackgroundBlur(Number(e.target.value))}
              className="w-28 accent-current"
            />
            <span className="w-8 text-right tabular-nums text-muted-foreground">
              {backgroundBlur}
            </span>
          </label>
        )}
        <label className="flex items-center gap-2">
          Audio cleanup
          <select
            value={audioCleanup}
            onChange={(e) => setAudioCleanup(e.target.value as AudioCleanup)}
            className="h-8 rounded-md border border-input bg-background px-2 text-sm"
          >
            {AUDIO_OPTIONS.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
        </label>
        {(
          [
            ["Burned-in captions", captions, setCaptions],
            ["Dynamic zooms", zooms, setZooms],
          ] as const
        ).map(([label, value, setter]) => (
          <label key={label} className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={value}
              onChange={(e) => setter(e.target.checked)}
              className="size-4 accent-current"
            />
            {label}
          </label>
        ))}
      </div>
      <Button onClick={() => void rerender()} disabled={busy || clip.status === "rendering"}>
        {busy ? <Loader2 className="size-4 animate-spin" /> : <RefreshCw className="size-4" />}
        Re-render clip
      </Button>
    </div>
  );
}

function ThumbnailsTab({ clip, onChanged }: { clip: Clip; onChanged: () => void }) {
  if (clip.thumbnails.length === 0) {
    return <p className="text-sm text-muted-foreground">No thumbnails generated yet.</p>;
  }
  return (
    <div className="grid grid-cols-3 gap-3">
      {clip.thumbnails.map((thumb) => (
        <button
          key={thumb.id}
          onClick={() => void api.selectThumbnail(clip.id, thumb.id).then(onChanged)}
          className={cn(
            "relative overflow-hidden rounded-lg border transition-all",
            thumb.selected && "ring-2 ring-primary",
          )}
        >
          <img src={thumb.url} alt={thumb.style} className="aspect-[9/16] w-full object-cover" />
          <span className="absolute bottom-1 left-1 rounded bg-black/70 px-1.5 py-0.5 text-xs text-white">
            {thumb.style}
          </span>
          {thumb.selected && (
            <span className="absolute right-1 top-1 rounded-full bg-primary p-1 text-primary-foreground">
              <Check className="size-3" />
            </span>
          )}
        </button>
      ))}
    </div>
  );
}

function MetadataTab({ clip }: { clip: Clip }) {
  const meta = clip.exports.find((e) => e.preset === "vertical-1080x1920")
    ?.platform_metadata as Partial<PlatformMetadata> | undefined;
  if (!meta || Object.keys(meta).length === 0) {
    return <p className="text-sm text-muted-foreground">No metadata generated yet.</p>;
  }
  const rows: [string, string][] = [
    ["YouTube Shorts title", meta.youtube_title ?? ""],
    ["TikTok title", meta.tiktok_title ?? ""],
    ["Instagram caption", meta.instagram_caption ?? ""],
    ["LinkedIn caption", meta.linkedin_caption ?? ""],
    ["X post", meta.x_post ?? ""],
    ["SEO description", meta.seo_description ?? ""],
    ["Hashtags", (meta.hashtags ?? []).map((h) => `#${h}`).join(" ")],
    ["Thumbnail text", meta.thumbnail_text ?? ""],
    ["Upload times", (meta.suggested_upload_times ?? []).join(" · ")],
  ];
  return (
    <div className="space-y-3">
      {rows
        .filter(([, value]) => value)
        .map(([label, value]) => (
          <CopyRow key={label} label={label} value={value} />
        ))}
    </div>
  );
}

function CopyRow({ label, value }: { label: string; value: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="rounded-lg border p-3">
      <div className="flex items-center justify-between">
        <span className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
          {label}
        </span>
        <Button
          size="sm"
          variant="ghost"
          onClick={() => {
            void navigator.clipboard.writeText(value);
            setCopied(true);
            setTimeout(() => setCopied(false), 1500);
          }}
        >
          {copied ? <Check className="size-3.5" /> : <Copy className="size-3.5" />}
        </Button>
      </div>
      <p className="mt-1 whitespace-pre-wrap text-sm">{value}</p>
    </div>
  );
}

function TranslateTab({ clip, onChanged }: { clip: Clip; onChanged: () => void }) {
  const [language, setLanguage] = useState("es");
  const [dub, setDub] = useState(false);
  const [busy, setBusy] = useState(false);

  const translatedExports = clip.exports.filter((e) => e.preset !== "vertical-1080x1920");

  const run = async () => {
    setBusy(true);
    try {
      await api.translate(clip.id, language, dub);
      onChanged();
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <select
          value={language}
          onChange={(e) => setLanguage(e.target.value)}
          className="h-9 rounded-md border border-input bg-background px-3 text-sm"
        >
          {Object.entries(LANGUAGES).map(([code, name]) => (
            <option key={code} value={code}>
              {name}
            </option>
          ))}
        </select>
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={dub}
            onChange={(e) => setDub(e.target.checked)}
            className="size-4"
          />
          Offline AI dub (requires TTS extra)
        </label>
        <Button onClick={() => void run()} disabled={busy}>
          {busy ? <Loader2 className="size-4 animate-spin" /> : <Languages className="size-4" />}
          Translate captions
        </Button>
      </div>
      {translatedExports.length > 0 && (
        <div className="space-y-2">
          {translatedExports.map((e) => (
            <div key={e.id} className="flex items-center justify-between rounded-lg border p-3 text-sm">
              <span>{e.preset}</span>
              {e.url && (
                <a
                  href={e.url}
                  download
                  className={buttonVariants({ variant: "secondary", size: "sm" })}
                >
                  Download
                </a>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

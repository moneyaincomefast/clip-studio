import { Link2, Loader2, Upload, Zap } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";

import {
  api,
  type AspectRatio,
  type Background,
  type FramingOptions,
  type LinkPreview,
} from "@/api/client";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

function isHttpUrl(value: string): boolean {
  try {
    const parsed = new URL(value);
    return parsed.protocol === "http:" || parsed.protocol === "https:";
  } catch {
    return false;
  }
}

function formatDuration(seconds: number): string {
  const s = Math.round(seconds);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const rest = String(s % 60).padStart(2, "0");
  return h > 0 ? `${h}:${String(m).padStart(2, "0")}:${rest}` : `${m}:${rest}`;
}

/** Debounced instant metadata for the pasted link. */
function useLinkPreview(url: string) {
  const [preview, setPreview] = useState<LinkPreview | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    const trimmed = url.trim();
    if (!isHttpUrl(trimmed)) {
      setPreview(null);
      setLoading(false);
      return;
    }
    const controller = new AbortController();
    setLoading(true);
    const timer = setTimeout(() => {
      api
        .previewLink(trimmed, controller.signal)
        .then((result) => {
          setPreview(result);
          setLoading(false);
        })
        .catch(() => {
          // Preview is best-effort; Make clips works without it.
          if (!controller.signal.aborted) {
            setPreview(null);
            setLoading(false);
          }
        });
    }, 350);
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [url]);

  return { preview, loading };
}

function LinkPreviewCard({ preview, loading }: { preview: LinkPreview | null; loading: boolean }) {
  if (loading) {
    return (
      <div className="mt-4 flex animate-pulse items-center gap-3 rounded-xl border bg-muted/30 p-3">
        <div className="h-14 w-24 shrink-0 rounded-lg bg-muted" />
        <div className="min-w-0 flex-1 space-y-2">
          <div className="h-3.5 w-3/4 rounded bg-muted" />
          <div className="h-3 w-1/3 rounded bg-muted" />
        </div>
      </div>
    );
  }
  if (!preview) return null;
  return (
    <div className="mt-4 flex items-center gap-3 rounded-xl border bg-muted/30 p-3">
      {preview.thumbnail_url && (
        <img
          src={preview.thumbnail_url}
          alt=""
          className="h-14 w-24 shrink-0 rounded-lg border object-cover"
        />
      )}
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm font-medium">{preview.title ?? "Untitled video"}</p>
        <p className="mt-0.5 truncate text-xs text-muted-foreground">
          {[preview.author, preview.duration_s ? formatDuration(preview.duration_s) : null]
            .filter(Boolean)
            .join(" · ")}
        </p>
      </div>
    </div>
  );
}

const RATIOS: { value: AspectRatio; label: string; w: number; h: number }[] = [
  { value: "9:16", label: "9:16", w: 10, h: 18 },
  { value: "1:1", label: "1:1", w: 15, h: 15 },
  { value: "16:9", label: "16:9", w: 18, h: 10 },
];

function RatioPicker({
  value,
  onChange,
}: {
  value: AspectRatio;
  onChange: (ratio: AspectRatio) => void;
}) {
  return (
    <div className="flex items-center gap-1 rounded-lg border bg-muted/40 p-1">
      {RATIOS.map((ratio) => (
        <button
          key={ratio.value}
          type="button"
          onClick={() => onChange(ratio.value)}
          className={cn(
            "flex items-center gap-2 rounded-md px-3 py-1.5 text-sm font-medium transition-colors",
            value === ratio.value
              ? "bg-background text-foreground shadow-sm"
              : "text-muted-foreground hover:text-foreground",
          )}
        >
          <span
            className="rounded-[2px] border-[1.5px] border-current"
            style={{ width: ratio.w, height: ratio.h }}
          />
          {ratio.label}
        </button>
      ))}
    </div>
  );
}

function BackgroundPicker({
  value,
  onChange,
}: {
  value: Background;
  onChange: (bg: Background) => void;
}) {
  return (
    <div className="flex items-center gap-1 rounded-lg border bg-muted/40 p-1">
      {(
        [
          { value: "blur", label: "Blurred", swatch: "bg-gradient-to-br from-neutral-400 to-neutral-600 blur-[1px]" },
          { value: "black", label: "Black", swatch: "bg-black" },
        ] as const
      ).map((bg) => (
        <button
          key={bg.value}
          type="button"
          onClick={() => onChange(bg.value)}
          className={cn(
            "flex items-center gap-2 rounded-md px-3 py-1.5 text-sm font-medium transition-colors",
            value === bg.value
              ? "bg-background text-foreground shadow-sm"
              : "text-muted-foreground hover:text-foreground",
          )}
        >
          <span className={cn("size-3.5 overflow-hidden rounded-full border", bg.swatch)} />
          {bg.label}
        </button>
      ))}
    </div>
  );
}

export function UploadPanel() {
  const navigate = useNavigate();
  const [dragging, setDragging] = useState(false);
  const [busy, setBusy] = useState<"upload" | "link" | null>(null);
  const [url, setUrl] = useState("");
  const [aspectRatio, setAspectRatio] = useState<AspectRatio>("9:16");
  const [background, setBackground] = useState<Background>("blur");
  const [error, setError] = useState<string | null>(null);
  const { preview, loading: previewLoading } = useLinkPreview(url);

  // Every import runs the same way: fast pipeline, generous discovery, as
  // many clips as possible. Blur strength and audio cleanup are adjusted on
  // the project page after the clips exist.
  const options: FramingOptions = {
    aspectRatio,
    background,
    backgroundBlur: 50,
    audioCleanup: "standard",
    discoveryMode: "generous",
    targetClipCount: 100,
    clipStyle: "viral",
    fast: true,
  };

  const handleFile = useCallback(
    async (file: File) => {
      setBusy("upload");
      setError(null);
      try {
        const result = await api.uploadVideo(file, options);
        navigate(`/projects/${result.project.id}`);
      } catch (e) {
        setError(e instanceof Error ? e.message : "Upload failed");
      } finally {
        setBusy(null);
      }
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [navigate, aspectRatio, background],
  );

  const handleLink = useCallback(async () => {
    if (!url.trim()) return;
    setBusy("link");
    setError(null);
    try {
      const result = await api.importLink(url.trim(), options, preview?.title);
      navigate(`/projects/${result.project.id}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Import failed");
    } finally {
      setBusy(null);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [url, navigate, aspectRatio, background, preview]);

  return (
    <div
      className={cn(
        "rounded-2xl border bg-card p-6 shadow-sm transition-colors sm:p-8",
        dragging && "border-primary bg-accent/60",
      )}
      onDragOver={(e) => {
        e.preventDefault();
        setDragging(true);
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={(e) => {
        e.preventDefault();
        setDragging(false);
        const file = e.dataTransfer.files[0];
        if (file) void handleFile(file);
      }}
    >
      {/* Primary flow: paste a link, press Make clips. */}
      <div className="flex flex-col gap-3 sm:flex-row">
        <div className="relative flex-1">
          <Link2 className="pointer-events-none absolute left-3.5 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
          <input
            type="url"
            value={url}
            placeholder="Paste a YouTube link…"
            onChange={(e) => setUrl(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && void handleLink()}
            className="h-12 w-full rounded-xl border border-input bg-background pl-10 pr-4 text-[15px] shadow-sm outline-none transition-shadow focus-visible:ring-2 focus-visible:ring-ring"
          />
        </div>
        <Button
          size="lg"
          className="h-12 rounded-xl px-6 text-[15px]"
          onClick={() => void handleLink()}
          disabled={busy !== null || !url.trim()}
        >
          {busy === "link" ? <Loader2 className="size-4 animate-spin" /> : <Zap className="size-4" />}
          Make clips
        </Button>
      </div>

      <LinkPreviewCard preview={preview} loading={previewLoading} />

      {/* Output options — everything else is tuned after upload. */}
      <div className="mt-5 flex flex-wrap items-center gap-x-5 gap-y-3">
        <RatioPicker value={aspectRatio} onChange={setAspectRatio} />
        <BackgroundPicker value={background} onChange={setBackground} />
      </div>

      {/* Secondary flow: local file. */}
      <div className="mt-5 flex items-center gap-3 border-t pt-4 text-sm text-muted-foreground">
        <Upload className="size-4 shrink-0" />
        <span>
          or drag a video file anywhere in this box —{" "}
          <label className="cursor-pointer font-medium text-foreground underline-offset-4 hover:underline">
            browse
            <input
              type="file"
              accept="video/*,.mkv,.webm"
              className="hidden"
              onChange={(e) => {
                const file = e.target.files?.[0];
                if (file) void handleFile(file);
                e.target.value = "";
              }}
            />
          </label>
        </span>
        {busy === "upload" && <Loader2 className="size-4 animate-spin" />}
      </div>

      {error && <p className="mt-3 text-sm text-destructive">{error}</p>}
    </div>
  );
}

import {
  ArrowLeft,
  Clapperboard,
  Copy,
  Download,
  FileText,
  Grid2X2,
  List,
  ListVideo,
  Loader2,
  Play,
  Search,
  Trash2,
  Volume2,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";

import { api, type AudioCleanup, type Clip, type ProjectDetail } from "@/api/client";
import { useJobEvents } from "@/api/ws";
import { ClipCard } from "@/components/ClipCard";
import { JobQueue } from "@/components/JobQueue";
import { TranscriptViewer } from "@/components/TranscriptViewer";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { cn } from "@/lib/utils";

type SortMode = "score" | "time" | "duration" | "category";
type ClipView = "list" | "grid";

function clipExport(clip: Clip) {
  return clip.exports.find((e) => e.preset === "vertical-1080x1920");
}

function metadataText(clips: Clip[]): string {
  return clips
    .map((clip, index) => {
      const meta = clipExport(clip)?.platform_metadata;
      if (!meta) return "";
      return [
        `Clip ${index + 1}`,
        meta.youtube_title,
        meta.tiktok_title,
        meta.instagram_caption,
        meta.hashtags?.map((h) => `#${h}`).join(" "),
      ]
        .filter(Boolean)
        .join("\n");
    })
    .filter(Boolean)
    .join("\n\n");
}

export function ProjectPage() {
  const { projectId } = useParams<{ projectId: string }>();
  const navigate = useNavigate();
  const [project, setProject] = useState<ProjectDetail | null>(null);
  const [showTranscript, setShowTranscript] = useState(false);
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState("all");
  const [category, setCategory] = useState("all");
  const [sort, setSort] = useState<SortMode>("score");
  const [view, setView] = useState<ClipView>("list");
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [renderBlur, setRenderBlur] = useState(50);
  const [renderAudio, setRenderAudio] = useState<AudioCleanup>("standard");
  const [applying, setApplying] = useState(false);
  const refreshTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const settingsSeeded = useRef(false);

  const refresh = useCallback(() => {
    if (!projectId) return;
    api.project(projectId).then(setProject).catch(() => {});
  }, [projectId]);

  useEffect(refresh, [refresh]);

  // Refresh clip list as jobs progress (debounced — clips appear as they render).
  useJobEvents(() => {
    if (refreshTimer.current) return;
    refreshTimer.current = setTimeout(() => {
      refreshTimer.current = null;
      refresh();
    }, 3000);
  });

  const baseClips = useMemo(
    () => project?.clips.filter((c) => c.status !== "rejected") ?? [],
    [project],
  );

  // Seed the render-settings bar from what the clips were rendered with.
  useEffect(() => {
    if (settingsSeeded.current || baseClips.length === 0) return;
    settingsSeeded.current = true;
    const artifacts = baseClips[0].artifacts;
    const blur = artifacts["background_blur"];
    if (typeof blur === "number") setRenderBlur(blur);
    if (artifacts["audio_cleanup"] === "voice") setRenderAudio("voice");
  }, [baseClips]);
  const categories = useMemo(
    () => Array.from(new Set(baseClips.map((c) => c.category).filter(Boolean))).sort(),
    [baseClips],
  );
  const visibleClips = useMemo(() => {
    const q = query.trim().toLowerCase();
    const filtered = baseClips.filter((clip) => {
      const matchesStatus = status === "all" || clip.status === status;
      const matchesCategory = category === "all" || clip.category === category;
      const text = `${clip.rationale ?? ""} ${clip.transcript_excerpt ?? ""}`.toLowerCase();
      return matchesStatus && matchesCategory && (!q || text.includes(q));
    });
    return filtered.sort((a, b) => {
      if (sort === "time") return a.start_s - b.start_s;
      if (sort === "duration") return b.end_s - b.start_s - (a.end_s - a.start_s);
      if (sort === "category") return (a.category ?? "").localeCompare(b.category ?? "");
      return (b.virality_score ?? 0) - (a.virality_score ?? 0);
    });
  }, [baseClips, category, query, sort, status]);

  if (!project) {
    return <p className="text-sm text-muted-foreground">Loading project…</p>;
  }

  const video = project.source_videos[0];
  const hasRunning = project.jobs.some((j) => j.status === "running" || j.status === "queued");
  const readyCount = baseClips.filter((c) => c.status === "ready").length;
  const failedCount = baseClips.filter((c) => c.status === "failed").length;
  const selectedClips = visibleClips.filter((clip) => selected.has(clip.id));
  const allVisibleSelected =
    visibleClips.length > 0 && visibleClips.every((clip) => selected.has(clip.id));

  const setClipSelected = (id: string, checked: boolean) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (checked) next.add(id);
      else next.delete(id);
      return next;
    });
  };

  const bulkReject = async () => {
    await Promise.all(selectedClips.map((clip) => api.rejectClip(clip.id)));
    setSelected(new Set());
    refresh();
  };

  const bulkDownload = () => {
    selectedClips.forEach((clip) => {
      const url = clipExport(clip)?.url;
      if (url) window.open(url, "_blank");
    });
  };

  const bulkCopyMetadata = () => {
    const text = metadataText(selectedClips);
    if (text) void navigator.clipboard.writeText(text);
  };

  // Re-render clips with the chosen blur/audio; applies to the selection, or
  // every ready clip when nothing is selected. Analysis is not re-run.
  const blurBackground = baseClips.some((c) => c.artifacts["background"] !== "black");
  const applyRenderSettings = async () => {
    const pool = selectedClips.length > 0 ? selectedClips : baseClips;
    const targets = pool.filter((clip) => clip.status === "ready");
    if (targets.length === 0 || applying) return;
    setApplying(true);
    try {
      await Promise.all(
        targets.map((clip) =>
          api
            .rerender(clip.id, { background_blur: renderBlur, audio_cleanup: renderAudio })
            .catch(() => {}),
        ),
      );
    } finally {
      setApplying(false);
      refresh();
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <Link
            to="/"
            className="mb-1 flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground"
          >
            <ArrowLeft className="size-3.5" /> All projects
          </Link>
          <h1 className="truncate text-2xl font-semibold tracking-tight">{project.title}</h1>
          {video?.duration_s != null && (
            <p className="text-sm text-muted-foreground">
              {Math.round(video.duration_s / 60)} min · {video.width}×{video.height}
            </p>
          )}
        </div>
        <div className="flex shrink-0 gap-2">
          <Button
            variant="secondary"
            onClick={() =>
              projectId &&
              void api
                .process(projectId, {
                  // Fast preset: clips + framing only, as many as possible.
                  discovery_mode: "generous",
                  target_clip_count: 100,
                  audio_cleanup: renderAudio,
                  background_blur: renderBlur,
                  captions: false,
                  thumbnails: false,
                  metadata: false,
                  remove_fillers: false,
                  tighten_pauses: false,
                  zooms: false,
                  diarize: false,
                  broll: false,
                })
                .then(refresh)
            }
            disabled={hasRunning}
          >
            <Play className="size-4" /> {hasRunning ? "Processing…" : "Process"}
          </Button>
          <Button
            variant="ghost"
            onClick={() => {
              if (projectId && confirm("Delete this project and all its clips?")) {
                void api.deleteProject(projectId).then(() => navigate("/"));
              }
            }}
          >
            <Trash2 className="size-4" />
          </Button>
        </div>
      </div>

      <div className="grid gap-3 sm:grid-cols-4">
        {[
          ["Generated", baseClips.length],
          ["Ready", readyCount],
          ["Failed", failedCount],
          ["Selected", selected.size],
        ].map(([label, value]) => (
          <Card key={label}>
            <CardContent className="p-4">
              <p className="text-xs font-medium uppercase text-muted-foreground">{label}</p>
              <p className="mt-1 text-2xl font-semibold tabular-nums">{value}</p>
            </CardContent>
          </Card>
        ))}
      </div>

      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="flex items-center gap-2 text-base">
            <ListVideo className="size-4" /> Jobs
          </CardTitle>
        </CardHeader>
        <CardContent>
          <JobQueue projectId={projectId} onJobFinished={refresh} />
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="pb-3">
          <button
            className="flex items-center gap-2 text-base font-semibold"
            onClick={() => setShowTranscript(!showTranscript)}
          >
            <FileText className="size-4" /> Transcript {showTranscript ? "▾" : "▸"}
          </button>
        </CardHeader>
        {showTranscript && projectId && (
          <CardContent>
            <TranscriptViewer projectId={projectId} />
          </CardContent>
        )}
      </Card>

      <div className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="flex items-center gap-2 text-lg font-semibold">
            <Clapperboard className="size-4" /> Clips
            <span className="text-sm font-normal text-muted-foreground">
              ({readyCount} ready)
            </span>
          </h2>
          <div className="flex flex-wrap items-center gap-2">
            {selectedClips.length > 0 && (
              <>
                <Badge variant="secondary">{selectedClips.length} selected</Badge>
                <Button size="sm" variant="outline" onClick={bulkDownload}>
                  <Download className="size-4" /> Download
                </Button>
                <Button size="sm" variant="outline" onClick={bulkCopyMetadata}>
                  <Copy className="size-4" /> Metadata
                </Button>
                <Button size="sm" variant="destructive" onClick={() => void bulkReject()}>
                  <Trash2 className="size-4" /> Reject
                </Button>
              </>
            )}
            <Button
              size="sm"
              variant={view === "list" ? "secondary" : "ghost"}
              onClick={() => setView("list")}
            >
              <List className="size-4" />
            </Button>
            <Button
              size="sm"
              variant={view === "grid" ? "secondary" : "ghost"}
              onClick={() => setView("grid")}
            >
              <Grid2X2 className="size-4" />
            </Button>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-x-5 gap-y-3 rounded-xl border bg-card p-3">
          {blurBackground && (
            <label className="flex items-center gap-2 text-sm text-muted-foreground">
              Blur
              <input
                type="range"
                min="0"
                max="100"
                value={renderBlur}
                onChange={(e) => setRenderBlur(Number(e.target.value))}
                className="w-28 accent-current"
              />
              <span className="w-8 text-right tabular-nums">{renderBlur}</span>
            </label>
          )}
          <label className="flex items-center gap-2 text-sm text-muted-foreground">
            <Volume2 className="size-4" />
            <select
              value={renderAudio}
              onChange={(e) => setRenderAudio(e.target.value as AudioCleanup)}
              className="h-8 rounded-md border border-input bg-background px-2 text-sm text-foreground"
            >
              <option value="standard">Standard audio</option>
              <option value="voice">Dialogue only</option>
            </select>
          </label>
          <Button
            size="sm"
            variant="outline"
            onClick={() => void applyRenderSettings()}
            disabled={applying || readyCount === 0}
          >
            {applying && <Loader2 className="size-3.5 animate-spin" />}
            Apply to {selectedClips.length > 0 ? `${selectedClips.length} selected` : "all clips"}
          </Button>
          <span className="text-xs text-muted-foreground">
            Dialogue only strips background noise so only speech is heard.
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2 rounded-xl border bg-card p-3">
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={allVisibleSelected}
              onChange={(e) => {
                const checked = e.target.checked;
                setSelected((prev) => {
                  const next = new Set(prev);
                  visibleClips.forEach((clip) => {
                    if (checked) next.add(clip.id);
                    else next.delete(clip.id);
                  });
                  return next;
                });
              }}
              className="size-4 accent-current"
            />
            Select visible
          </label>
          <div className="relative min-w-56 flex-1">
            <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search rationale or transcript"
              className="h-9 w-full rounded-md border border-input bg-background pl-9 pr-3 text-sm outline-none focus-visible:ring-1 focus-visible:ring-ring"
            />
          </div>
          <select
            value={status}
            onChange={(e) => setStatus(e.target.value)}
            className="h-9 rounded-md border border-input bg-background px-2 text-sm"
          >
            <option value="all">All statuses</option>
            <option value="ready">Ready</option>
            <option value="rendering">Rendering</option>
            <option value="failed">Failed</option>
            <option value="candidate">Candidate</option>
          </select>
          <select
            value={category}
            onChange={(e) => setCategory(e.target.value)}
            className="h-9 rounded-md border border-input bg-background px-2 text-sm"
          >
            <option value="all">All categories</option>
            {categories.map((c) => (
              <option key={c} value={c ?? ""}>
                {c}
              </option>
            ))}
          </select>
          <select
            value={sort}
            onChange={(e) => setSort(e.target.value as SortMode)}
            className="h-9 rounded-md border border-input bg-background px-2 text-sm"
          >
            <option value="score">Sort by score</option>
            <option value="time">Sort by time</option>
            <option value="duration">Sort by duration</option>
            <option value="category">Sort by category</option>
          </select>
        </div>

        {visibleClips.length === 0 ? (
          <p className="rounded-xl border bg-card p-6 text-sm text-muted-foreground">
            {hasRunning
              ? "Clips will appear here as they render."
              : "No clips match the current review filters."}
          </p>
        ) : (
          <div
            className={cn(
              view === "grid" ? "grid gap-3 lg:grid-cols-2" : "space-y-3",
            )}
          >
            {visibleClips.map((clip) => (
              <ClipCard
                key={clip.id}
                clip={clip}
                sourceUrl={project?.source_videos[0]?.media_url ?? ""}
                onChanged={refresh}
                selected={selected.has(clip.id)}
                onSelectedChange={(checked) => setClipSelected(clip.id, checked)}
                compact={view === "grid"}
              />
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

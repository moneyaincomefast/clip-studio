/** Typed API client. Same-origin in production; Vite proxies /api in dev. */

export interface ComponentHealth {
  status: "ok" | "error";
  detail: string | null;
}

export interface HealthResponse {
  status: "ok" | "degraded";
  components: Record<string, ComponentHealth>;
  version: string;
}

export type JobStatus = "queued" | "running" | "succeeded" | "failed" | "cancelled";

/** Output canvas: the whole frame is fitted into it over the background. */
export type AspectRatio = "9:16" | "1:1" | "16:9";
/** What fills the empty canvas space around the fitted video. */
export type Background = "blur" | "black";
export type DiscoveryMode = "generous" | "balanced" | "strict";
export type ClipStyle =
  | "viral"
  | "educational"
  | "podcast"
  | "sales"
  | "motivational"
  | "funny"
  | "controversial"
  | "highlights";
export type AudioCleanup = "off" | "light" | "standard" | "strong" | "voice";

export interface FramingOptions {
  aspectRatio: AspectRatio;
  background: Background;
  backgroundBlur: number;
  audioCleanup: AudioCleanup;
  discoveryMode: DiscoveryMode;
  targetClipCount: number | null;
  clipStyle: ClipStyle;
  fast: boolean;
}

export interface Job {
  id: string;
  project_id: string;
  kind: string;
  status: JobStatus;
  stage: string | null;
  progress: number;
  error: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface SourceVideo {
  id: string;
  origin: string;
  source_url: string | null;
  original_filename: string | null;
  duration_s: number | null;
  width: number | null;
  height: number | null;
  fps: number | null;
  size_bytes: number | null;
  /** Streamable source file URL; empty until the download finishes. */
  media_url: string;
}

export interface Thumbnail {
  id: string;
  style: string;
  selected: boolean;
  url: string;
}

export interface PlatformMetadata {
  youtube_title: string;
  tiktok_title: string;
  instagram_caption: string;
  linkedin_caption: string;
  x_post: string;
  seo_description: string;
  hashtags: string[];
  thumbnail_text: string;
  suggested_upload_times: string[];
}

export interface Export {
  id: string;
  preset: string;
  width: number;
  height: number;
  size_bytes: number | null;
  platform_metadata: Partial<PlatformMetadata>;
  url: string;
}

export interface CaptionTrack {
  id: string;
  language: string;
  theme: string;
}

export type ClipStatus = "candidate" | "rendering" | "ready" | "failed" | "rejected";

export interface Clip {
  id: string;
  project_id: string;
  source_video_id: string;
  start_s: number;
  end_s: number;
  duration_target: number | null;
  category: string | null;
  virality_score: number | null;
  rationale: string | null;
  transcript_excerpt: string | null;
  status: ClipStatus;
  artifacts: Record<string, unknown>;
  thumbnails: Thumbnail[];
  exports: Export[];
  caption_tracks: CaptionTrack[];
}

export interface Project {
  id: string;
  title: string;
  created_at: string;
  source_videos: SourceVideo[];
}

export interface ProjectDetail extends Project {
  clips: Clip[];
  jobs: Job[];
}

export interface ImportResponse {
  project: Project;
  job: Job | null;
}

/** Instant metadata for a pasted link, shown before Make clips. */
export interface LinkPreview {
  title: string | null;
  author: string | null;
  thumbnail_url: string | null;
  duration_s: number | null;
  provider: "oembed" | "yt-dlp";
}

export interface Theme {
  name: string;
  font: string;
  text_color: string;
  highlight_color: string;
  uppercase: boolean;
}

export interface TranscriptSegment {
  id: number;
  s: number;
  e: number;
  text: string;
  speaker: string | null;
}

export interface TranscriptData {
  language: string;
  text: string;
  segments: TranscriptSegment[];
}

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, init);
  if (!response.ok) {
    let message = response.statusText;
    try {
      const body = await response.json();
      message = body?.error?.message ?? body?.detail?.[0]?.msg ?? message;
    } catch {
      // non-JSON error body; keep statusText
    }
    throw new ApiError(response.status, message);
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

function post<T>(path: string, body?: unknown): Promise<T> {
  return request<T>(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}

export const api = {
  health: () => request<HealthResponse>("/api/health"),

  projects: () => request<Project[]>("/api/projects"),
  project: (id: string) => request<ProjectDetail>(`/api/projects/${id}`),
  deleteProject: (id: string) => request<void>(`/api/projects/${id}`, { method: "DELETE" }),
  process: (projectId: string, options: Record<string, unknown> = {}) =>
    post<Job>(`/api/projects/${projectId}/process`, options),
  transcript: (projectId: string) =>
    request<TranscriptData>(`/api/projects/${projectId}/transcript`),

  previewLink: (url: string, signal?: AbortSignal) =>
    request<LinkPreview>(`/api/imports/link/preview?url=${encodeURIComponent(url)}`, { signal }),
  importLink: (url: string, options: FramingOptions, title?: string | null) =>
    post<ImportResponse>("/api/imports/link", {
      url,
      title: title ?? undefined,
      aspect_ratio: options.aspectRatio,
      background: options.background,
      background_blur: options.backgroundBlur,
      audio_cleanup: options.audioCleanup,
      discovery_mode: options.discoveryMode,
      target_clip_count: options.targetClipCount,
      clip_style: options.clipStyle,
      fast: options.fast,
    }),
  uploadVideo: (file: File, options: FramingOptions): Promise<ImportResponse> => {
    const form = new FormData();
    form.append("file", file);
    const params = new URLSearchParams({
      aspect_ratio: options.aspectRatio,
      background: options.background,
      background_blur: String(options.backgroundBlur),
      audio_cleanup: options.audioCleanup,
      discovery_mode: options.discoveryMode,
      clip_style: options.clipStyle,
      fast: String(options.fast),
    });
    if (options.targetClipCount != null) {
      params.set("target_clip_count", String(options.targetClipCount));
    }
    return request<ImportResponse>(`/api/imports/upload?${params}`, {
      method: "POST",
      body: form,
    });
  },

  jobs: (projectId?: string) =>
    request<Job[]>(`/api/jobs${projectId ? `?project_id=${projectId}` : ""}`),
  retryJob: (jobId: string) => post<Job>(`/api/jobs/${jobId}/retry`, {}),

  clip: (id: string) => request<Clip>(`/api/clips/${id}`),
  themes: () => request<Theme[]>("/api/clips/themes"),
  rerender: (clipId: string, options: Record<string, unknown>) =>
    post<Job>(`/api/clips/${clipId}/rerender`, options),
  translate: (clipId: string, language: string, dub: boolean) =>
    post<Job>(`/api/clips/${clipId}/translate`, { language, dub }),
  selectThumbnail: (clipId: string, thumbnailId: string) =>
    post<Clip>(`/api/clips/${clipId}/thumbnail`, { thumbnail_id: thumbnailId }),
  rejectClip: (clipId: string) => request<void>(`/api/clips/${clipId}`, { method: "DELETE" }),
};

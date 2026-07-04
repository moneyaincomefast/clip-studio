import { ChevronDown, ChevronUp, Copy, Download, Flame, Trash2 } from "lucide-react";
import { useState } from "react";

import { api, type Clip } from "@/api/client";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { ClipDetail } from "@/components/ClipDetail";

function fmt(seconds: number): string {
  const m = Math.floor(seconds / 60);
  const s = Math.floor(seconds % 60);
  return `${m}:${s.toString().padStart(2, "0")}`;
}

export function ClipCard({
  clip,
  sourceUrl = "",
  onChanged,
  selected = false,
  onSelectedChange,
  compact = false,
}: {
  clip: Clip;
  sourceUrl?: string;
  onChanged: () => void;
  selected?: boolean;
  onSelectedChange?: (selected: boolean) => void;
  compact?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const mainExport = clip.exports.find((e) => e.preset === "vertical-1080x1920");
  const score = Math.round(clip.virality_score ?? 0);
  const duration = clip.end_s - clip.start_s;
  const scoreBreakdown = clip.artifacts["score_breakdown"] as
    | Record<string, number>
    | undefined;
  const meta = mainExport?.platform_metadata;
  const metadataText = meta
    ? [
        meta.youtube_title,
        meta.tiktok_title,
        meta.instagram_caption,
        meta.hashtags?.map((h) => `#${h}`).join(" "),
      ]
        .filter(Boolean)
        .join("\n")
    : "";

  return (
    <Card className={compact ? "h-full" : undefined}>
      <CardHeader className="pb-3">
        <div className="flex items-start justify-between gap-3">
          <div className="flex min-w-0 gap-3">
            {onSelectedChange && (
              <input
                type="checkbox"
                checked={selected}
                onChange={(e) => onSelectedChange(e.target.checked)}
                className="mt-1 size-4 shrink-0 accent-current"
                aria-label="Select clip"
              />
            )}
            <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <Badge className="gap-1">
                <Flame className="size-3" /> {score}
              </Badge>
              {clip.category && <Badge variant="secondary">{clip.category}</Badge>}
              <Badge variant="outline">
                {fmt(clip.start_s)} – {fmt(clip.end_s)}
              </Badge>
              <Badge variant="outline">{duration.toFixed(0)}s</Badge>
              {clip.status !== "ready" && (
                <Badge variant={clip.status === "failed" ? "destructive" : "secondary"}>
                  {clip.status}
                </Badge>
              )}
            </div>
            {clip.rationale && (
              <p className="mt-2 text-sm text-muted-foreground">{clip.rationale}</p>
            )}
            {scoreBreakdown && !compact && (
              <div className="mt-2 flex flex-wrap gap-1.5 text-xs text-muted-foreground">
                {Object.entries(scoreBreakdown).map(([key, value]) => (
                  <span key={key} className="rounded-md bg-muted px-1.5 py-0.5">
                    {key.replaceAll("_", " ")} {Math.round(value)}
                  </span>
                ))}
              </div>
            )}
            </div>
          </div>
          <div className="flex shrink-0 flex-wrap justify-end gap-2">
            {metadataText && (
              <Button
                size="sm"
                variant="ghost"
                onClick={() => void navigator.clipboard.writeText(metadataText)}
                title="Copy metadata"
              >
                <Copy className="size-4" />
              </Button>
            )}
            {mainExport?.url && (
              <a
                href={mainExport.url}
                download
                className={buttonVariants({ variant: "secondary", size: "sm" })}
              >
                <Download className="size-4" /> MP4
              </a>
            )}
            <Button
              size="sm"
              variant="ghost"
              onClick={() => void api.rejectClip(clip.id).then(onChanged)}
              title="Reject clip"
            >
              <Trash2 className="size-4" />
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setOpen(!open)}>
              {open ? <ChevronUp className="size-4" /> : <ChevronDown className="size-4" />}
            </Button>
          </div>
        </div>
      </CardHeader>
      {open && (
        <CardContent>
          <ClipDetail clip={clip} sourceUrl={sourceUrl} onChanged={onChanged} />
        </CardContent>
      )}
    </Card>
  );
}

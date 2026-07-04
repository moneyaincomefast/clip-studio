import { useEffect, useState } from "react";

import { api, type TranscriptData } from "@/api/client";
import { Badge } from "@/components/ui/badge";

function fmt(seconds: number): string {
  const m = Math.floor(seconds / 60);
  const s = Math.floor(seconds % 60);
  return `${m}:${s.toString().padStart(2, "0")}`;
}

export function TranscriptViewer({ projectId }: { projectId: string }) {
  const [transcript, setTranscript] = useState<TranscriptData | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .transcript(projectId)
      .then(setTranscript)
      .catch((e) => setError(e instanceof Error ? e.message : "failed"));
  }, [projectId]);

  if (error) return <p className="text-sm text-muted-foreground">No transcript yet.</p>;
  if (!transcript) return <p className="text-sm text-muted-foreground">Loading…</p>;

  return (
    <div className="max-h-96 space-y-2 overflow-y-auto pr-2">
      {transcript.segments.map((seg) => (
        <div key={seg.id} className="flex gap-3 text-sm">
          <span className="w-12 shrink-0 tabular-nums text-muted-foreground">{fmt(seg.s)}</span>
          {seg.speaker && (
            <Badge variant="outline" className="h-5 shrink-0">
              {seg.speaker}
            </Badge>
          )}
          <p>{seg.text}</p>
        </div>
      ))}
    </div>
  );
}

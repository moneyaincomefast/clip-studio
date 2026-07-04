import { RotateCcw } from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import { api, type Job } from "@/api/client";
import { useJobEvents } from "@/api/ws";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";

const STATUS_VARIANT: Record<string, "default" | "secondary" | "destructive" | "success"> = {
  queued: "secondary",
  running: "default",
  succeeded: "success",
  failed: "destructive",
  cancelled: "secondary",
};

export function JobQueue({
  projectId,
  onJobFinished,
}: {
  projectId?: string;
  onJobFinished?: () => void;
}) {
  const [jobs, setJobs] = useState<Job[]>([]);
  const [live, setLive] = useState<Record<string, { stage?: string; progress?: number }>>({});

  const refresh = useCallback(() => {
    api.jobs(projectId).then(setJobs).catch(() => {});
  }, [projectId]);

  useEffect(refresh, [refresh]);

  useJobEvents((event) => {
    if (event.event === "progress") {
      setLive((prev) => ({
        ...prev,
        [event.job_id]: { stage: event.stage, progress: event.progress },
      }));
    } else {
      refresh();
      if ((event.event === "succeeded" || event.event === "failed") && onJobFinished) {
        onJobFinished();
      }
    }
  });

  const visible = jobs.filter((j) => !projectId || j.project_id === projectId);
  if (visible.length === 0) {
    return <p className="text-sm text-muted-foreground">No jobs yet.</p>;
  }

  return (
    <div className="space-y-3">
      {visible.map((job) => {
        const overlay = live[job.id];
        const progress =
          job.status === "running" ? (overlay?.progress ?? job.progress) : job.progress;
        const stage = overlay?.stage ?? job.stage;
        return (
          <div key={job.id} className="rounded-lg border p-3">
            <div className="flex items-center justify-between gap-3">
              <div className="flex items-center gap-2 text-sm">
                <span className="font-medium capitalize">{job.kind}</span>
                {stage && job.status === "running" && (
                  <span className="text-muted-foreground">· {stage}</span>
                )}
              </div>
              <div className="flex items-center gap-2">
                {job.kind === "process" &&
                  (job.status === "failed" || job.status === "cancelled") && (
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => void api.retryJob(job.id).then(refresh)}
                    >
                      <RotateCcw className="size-3.5" /> Retry
                    </Button>
                  )}
                <Badge variant={STATUS_VARIANT[job.status] ?? "secondary"}>{job.status}</Badge>
              </div>
            </div>
            {(job.status === "running" || job.status === "queued") && (
              <div className="mt-2 flex items-center gap-3">
                <Progress value={progress} className="flex-1" />
                <span className="w-10 text-right text-xs tabular-nums text-muted-foreground">
                  {Math.round(progress)}%
                </span>
              </div>
            )}
            {job.error && (
              <p className="mt-2 break-words text-xs text-destructive">{job.error}</p>
            )}
          </div>
        );
      })}
    </div>
  );
}

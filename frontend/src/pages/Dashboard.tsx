import { Clapperboard, ListVideo } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { api, type Project } from "@/api/client";
import { JobQueue } from "@/components/JobQueue";
import { UploadPanel } from "@/components/UploadPanel";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

function describe(project: Project): string {
  const video = project.source_videos[0];
  if (!video) return "";
  const parts: string[] = [];
  if (video.duration_s) parts.push(`${Math.round(video.duration_s / 60)} min`);
  if (video.origin === "youtube") parts.push("YouTube");
  return parts.join(" · ");
}

export function Dashboard() {
  const [projects, setProjects] = useState<Project[]>([]);

  const refresh = useCallback(() => {
    api.projects().then(setProjects).catch(() => {});
  }, []);

  useEffect(refresh, [refresh]);

  return (
    <div className="space-y-10">
      <div className="pt-2 text-center">
        <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">
          Long videos in. Ready-to-post clips out.
        </h1>
        <p className="mx-auto mt-3 max-w-xl text-[15px] text-muted-foreground">
          Paste a link, pick your format, press{" "}
          <span className="font-medium text-foreground">Make clips</span> — the AI finds the best
          moments and frames them for you.
        </p>
      </div>

      <UploadPanel />

      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="flex items-center gap-2 text-base">
            <ListVideo className="size-4" /> Processing queue
          </CardTitle>
        </CardHeader>
        <CardContent>
          <JobQueue onJobFinished={refresh} />
        </CardContent>
      </Card>

      <div>
        <h2 className="mb-3 flex items-center gap-2 text-lg font-semibold">
          <Clapperboard className="size-4" /> Projects
        </h2>
        {projects.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            Nothing here yet — import your first video above.
          </p>
        ) : (
          <div className="grid gap-3 sm:grid-cols-2">
            {projects.map((project) => (
              <Link key={project.id} to={`/projects/${project.id}`}>
                <Card className="h-full transition-colors hover:bg-accent/50">
                  <CardHeader className="pb-2">
                    <CardTitle className="truncate text-base">{project.title}</CardTitle>
                  </CardHeader>
                  <CardContent className="flex items-center gap-2 text-sm text-muted-foreground">
                    {describe(project) && <Badge variant="outline">{describe(project)}</Badge>}
                    <span>{new Date(project.created_at).toLocaleDateString()}</span>
                  </CardContent>
                </Card>
              </Link>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

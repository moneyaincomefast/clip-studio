import { useEffect, useRef } from "react";

export interface JobEvent {
  job_id: string;
  event: "started" | "progress" | "succeeded" | "failed" | "ping";
  stage?: string;
  progress?: number;
  message?: string;
  error?: string;
}

/** Subscribe to live job events (all jobs, or one job when jobId given). */
export function useJobEvents(onEvent: (event: JobEvent) => void, jobId?: string) {
  const handler = useRef(onEvent);
  handler.current = onEvent;

  useEffect(() => {
    const protocol = window.location.protocol === "https:" ? "wss" : "ws";
    const path = jobId ? `/ws/jobs/${jobId}` : "/ws/jobs";
    let socket: WebSocket | null = null;
    let closed = false;
    let retry: ReturnType<typeof setTimeout>;

    const connect = () => {
      socket = new WebSocket(`${protocol}://${window.location.host}${path}`);
      socket.onmessage = (message) => {
        try {
          const event = JSON.parse(message.data) as JobEvent;
          if (event.event !== "ping") handler.current(event);
        } catch {
          // ignore malformed frames
        }
      };
      socket.onclose = () => {
        if (!closed) retry = setTimeout(connect, 2000);
      };
    };
    connect();

    return () => {
      closed = true;
      clearTimeout(retry);
      socket?.close();
    };
  }, [jobId]);
}

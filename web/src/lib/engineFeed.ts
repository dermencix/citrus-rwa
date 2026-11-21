/**
 * Live book of the matching engine (M7.5). Vite proxies `/engine-ws` to the engine's `/ws`
 * (loopback only). The feed is a change signal, not a second source: a snapshot or any event of the
 * lot refreshes the exchange queries, which read the API. Without the feed (engine down, lot not
 * registered yet) those queries poll instead.
 */
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { EXCHANGE_KEY } from "./queries";

export type FeedState = "connecting" | "live" | "polling";

const RETRY_MS = 5_000;
const COALESCE_MS = 200;

export type FeedMessage =
  { type: "snapshot"; lastSeq: number } | { type: "event"; seq: number; kind: string };

/** One message of the engine's `/ws` stream, or null if it is not one. */
export function parseFeedMessage(data: unknown): FeedMessage | null {
  if (typeof data !== "string") return null;
  let msg: unknown;
  try {
    msg = JSON.parse(data);
  } catch {
    return null;
  }
  if (typeof msg !== "object" || msg === null || !("type" in msg)) return null;
  if (msg.type === "snapshot" && "book" in msg && typeof msg.book === "object" && msg.book !== null) {
    const lastSeq = "last_seq" in msg.book ? Number(msg.book.last_seq) : 0;
    return { type: "snapshot", lastSeq };
  }
  if (msg.type === "event" && "seq" in msg && "event" in msg && typeof msg.event === "object" && msg.event) {
    const kind = "type" in msg.event ? String(msg.event.type) : "unknown";
    return { type: "event", seq: Number(msg.seq), kind };
  }
  return null;
}

export function feedUrl(location: Pick<Location, "protocol" | "host">, lotId: number): string {
  return `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/engine-ws?lot=${lotId}`;
}

/** Keeps a WebSocket to the engine for one lot; returns whether the page is live or polling. */
export function useEngineFeed(lotId: number | undefined): FeedState {
  const queryClient = useQueryClient();
  const [state, setState] = useState<FeedState>("polling");

  useEffect(() => {
    if (lotId === undefined) return;
    let stopped = false;
    let socket: WebSocket | undefined;
    let retry: ReturnType<typeof setTimeout> | undefined;
    let flush: ReturnType<typeof setTimeout> | undefined;

    const refresh = () => {
      if (flush !== undefined) return;
      flush = setTimeout(() => {
        flush = undefined;
        void queryClient.invalidateQueries({ queryKey: EXCHANGE_KEY });
      }, COALESCE_MS);
    };
    const connect = () => {
      setState("connecting");
      socket = new WebSocket(feedUrl(window.location, lotId));
      socket.onmessage = (message) => {
        const parsed = parseFeedMessage(message.data);
        if (parsed === null) return;
        if (parsed.type === "snapshot") setState("live");
        refresh();
      };
      socket.onclose = () => {
        if (stopped) return;
        setState("polling");
        retry = setTimeout(connect, RETRY_MS);
      };
      socket.onerror = () => socket?.close();
    };
    connect();
    return () => {
      stopped = true;
      clearTimeout(retry);
      clearTimeout(flush);
      socket?.close();
    };
  }, [lotId, queryClient]);

  return lotId === undefined ? "polling" : state;
}

"use client";

import { SessionList } from "./SessionList";
import { useScenarios } from "./useScenarios";
import { useSessions } from "./useSessions";

export function HistoryView() {
  const list = useSessions();
  const { scenarios } = useScenarios();
  return <SessionList list={list} scenarios={scenarios} heading="Your sessions" />;
}

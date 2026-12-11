import { AppShell } from "@/components/layout/AppShell";
import { HomeDashboard } from "@/features/home/HomeDashboard";

export default function HomePage() {
  return (
    <AppShell>
      <div className="page-head">
        <p className="brand-line" lang="ja">
          日本語で、話そう。
        </p>
        <h1>What would you like to talk about?</h1>
      </div>
      <HomeDashboard />
    </AppShell>
  );
}

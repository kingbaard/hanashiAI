import { SiteHeader } from "@/components/SiteHeader";
import { PreferencesForm } from "@/features/profile/PreferencesForm";
import { NewSessionForm } from "@/features/sessions/NewSessionForm";
import { SessionList } from "@/features/sessions/SessionList";

export default function HomePage() {
  return (
    <>
      <SiteHeader />
      <main id="main" className="home">
        <h1>
          Practice spoken Japanese <span lang="ja">話してみよう</span>
        </h1>
        <div className="two-column">
          <div className="stack">
            <NewSessionForm />
            <PreferencesForm />
          </div>
          <SessionList />
        </div>
      </main>
    </>
  );
}

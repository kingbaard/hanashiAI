import Link from "next/link";
import { AppShell } from "@/components/layout/AppShell";
import { AppearanceForm } from "@/features/profile/AppearanceForm";
import { PreferencesForm } from "@/features/profile/PreferencesForm";

export const metadata = { title: "Settings · hanashiAI" };

export default function SettingsPage() {
  return (
    <AppShell>
      <div className="page-head">
        <h1>Settings</h1>
      </div>
      <div className="settings">
        <PreferencesForm />
        <AppearanceForm />
        <section className="panel" aria-labelledby="voice-h">
          <h2 id="voice-h">Voice</h2>
          <p>
            Microphone, pause length, interrupting your partner and push-to-talk are under{" "}
            <strong>Options</strong> next to the microphone in a conversation, so you can change
            them while you talk.
          </p>
        </section>
        <section className="panel" aria-labelledby="privacy-h">
          <h2 id="privacy-h">Privacy</h2>
          <p>
            Your recordings, transcripts and feedback are stored on this hanashiAI server. Speech
            recognition, replies, speech and feedback come from the services set up on it.
            Pronunciation is not assessed.
          </p>
          <p>
            Deleting a conversation in your <Link href="/history">history</Link> removes its
            recordings, transcripts, replies and feedback.
          </p>
        </section>
      </div>
    </AppShell>
  );
}

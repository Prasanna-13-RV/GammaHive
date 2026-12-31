import { PageHeader } from "@/components/page-header";
import { CoinDCXSettings } from "@/components/coindcx-settings";
import { PasswordForm } from "@/components/password-form";
import { ProfileForm } from "@/components/profile-form";
import { AgentNames } from "@/components/agent-names";
import { GeminiSettings } from "@/components/gemini-settings";
import { LiveLimits } from "@/components/live-limits";

export default function SettingsPage() {
  return (
    <div className="page-stack settings-page">
      <PageHeader eyebrow="YOUR ACCOUNT" title="Account" accent="settings">
        Manage your profile, sign-in security, and exchange connection.
      </PageHeader>
      <div className="settings-intro"><strong>Your private workspace</strong><span>Profile, exchange credentials, AI keys and team preferences are managed separately.</span></div>
      <CoinDCXSettings />
      <LiveLimits />
      <GeminiSettings />
      <AgentNames />
      <div className="settings-account-grid"><ProfileForm /><PasswordForm /></div>
    </div>
  );
}

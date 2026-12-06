import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "hanashiAI",
  description:
    "Desktop Japanese conversation practice with trustworthy, revision-matched feedback.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}

import type { Metadata, Viewport } from "next";
import "@fontsource/ibm-plex-sans/latin-400.css";
import "@fontsource/ibm-plex-sans/latin-500.css";
import "@fontsource/ibm-plex-sans/latin-600.css";
import "@fontsource/ibm-plex-sans/latin-700.css";
import "@fontsource/jetbrains-mono/latin-400.css";
import "@fontsource/jetbrains-mono/latin-500.css";
import "@fontsource/jetbrains-mono/latin-600.css";
import "./globals.css";
import { TelemetryProvider } from "@/components/TelemetryProvider";
import { AppShell } from "@/components/AppShell";

export const metadata: Metadata = {
  title: "NX·AI — Local AI Workspace",
  description: "Warm, offline-first local AI chat, image generation, file studio, and Hexagon NPU telemetry on RedMagic 10 Pro",
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  maximumScale: 5,
  viewportFit: "cover",
  themeColor: [
    { media: "(prefers-color-scheme: dark)", color: "#0a0a0a" },
    { media: "(prefers-color-scheme: light)", color: "#F7F3EC" },
  ],
};

const themeInitScript = `(function(){try{var t=localStorage.getItem('nx-ai-theme');var d=t==='light'?false:true;document.documentElement.classList.toggle('dark',d);document.documentElement.setAttribute('data-theme',d?'dark':'light');}catch(e){}})();`;

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className="dark" data-theme="dark" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: themeInitScript }} />
        {/* Downloads tab controls (Pause/Resume/Retry, speed limit, max concurrency) */}
        <script src="/nx-downloads-tab.js" defer />
      </head>
      <body className="antialiased bg-canvas text-fg selection:bg-accent selection:text-on-accent">
        <TelemetryProvider>
          <AppShell>{children}</AppShell>
        </TelemetryProvider>
      </body>
    </html>
  );
}

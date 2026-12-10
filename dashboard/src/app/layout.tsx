import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import "./globals.css";
import { UltronProvider } from "@/components/UltronProvider";
import { DashboardShell } from "@/components/DashboardShell";

const geistSans = Geist({
  variable: "--font-geist-sans",
  subsets: ["latin"],
});

const geistMono = Geist_Mono({
  variable: "--font-geist-mono",
  subsets: ["latin"],
});

export const metadata: Metadata = {
  title: "Ultron Mission Control",
  description:
    "Control the Ultron job-application agent, inspect database records, and view/control the remote browser live.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html
      lang="en"
      className={`${geistSans.variable} ${geistMono.variable} h-full dark antialiased`}
    >
      <body className="min-h-full bg-zinc-950 text-zinc-100">
        <UltronProvider>
          <DashboardShell>{children}</DashboardShell>
        </UltronProvider>
      </body>
    </html>
  );
}

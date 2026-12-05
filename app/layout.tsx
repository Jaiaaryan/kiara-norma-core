import type { Metadata } from "next";
import { Geist, Geist_Mono, Tiny5 } from "next/font/google";
import localFont from "next/font/local";
import App from "@/components/App";
import "./globals.css";

const geistSans = Geist({ variable: "--font-geist-sans", subsets: ["latin"] });
const geistMono = Geist_Mono({ variable: "--font-geist-mono", subsets: ["latin"] });
const tiny5 = Tiny5({ variable: "--font-tiny5", weight: "400", subsets: ["latin"] });
const departure = localFont({
  src: "./fonts/DepartureMono-Regular.woff2",
  variable: "--font-departure",
  display: "swap",
});

export const metadata: Metadata = {
  title: "PCB Bench Twin",
  description: "Digital twin of the robotic PCB test bench: AI test planning, vision and collision-free probing.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html
      lang="en"
      className={`${geistSans.variable} ${geistMono.variable} ${tiny5.variable} ${departure.variable}`}
    >
      <body><App>{children}</App></body>
    </html>
  );
}

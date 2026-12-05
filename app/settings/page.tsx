import type { Metadata } from "next";
import { SettingsPanel } from "@/components/ui/panels/SettingsPanel";

export const metadata: Metadata = { title: "Settings · PCB Bench Twin" };

export default function SettingsPage() {
  return <SettingsPanel />;
}

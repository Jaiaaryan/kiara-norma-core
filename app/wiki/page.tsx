import type { Metadata } from "next";
import { WikiPanel } from "@/components/ui/panels/WikiPanel";

export const metadata: Metadata = { title: "Wiki · PCB Bench Twin" };

export default function WikiPage() {
  return <WikiPanel />;
}

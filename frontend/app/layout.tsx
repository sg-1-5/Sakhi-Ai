import type { Metadata } from "next";
import type { ReactNode } from "react";
import "./globals.css";

export const metadata: Metadata = {
  title: "Sakhi AI",
  description: "Your Intelligent Companion for Menstrual Health and Everyday Comfort.",
};

export default function RootLayout({ children }: Readonly<{ children: ReactNode }>) {
  return (
    <html lang="en">
      <body>{process.env.NEXT_PUBLIC_SAKHI_PUBLIC_PROTOTYPE === "true" && <div role="status" className="demo-banner">Experimental Sakhi AI prototype. Use the fictional examples provided. Keep real health information out of this site.</div>}{process.env.NEXT_PUBLIC_SAKHI_DEMO_MODE === "true" && <div role="status" style={{ background: "#73263b", color: "white", padding: "0.8rem", textAlign: "center" }}>Synthetic demonstration only. All records are fictional. Do not enter personal information. Editing and chat are disabled.</div>}{children}</body>
    </html>
  );
}

import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "CO-PO Marks Entry Workspace",
  description: "SVKM's NMIMS CO-PO Marks Entry Sheet Generator & Web Workspace",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}

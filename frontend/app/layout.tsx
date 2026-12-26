import type { Metadata } from "next";
import type { ReactNode } from "react";
import { Geist } from "next/font/google";
import { SiteNav } from "@/components/SiteNav";
import { Providers } from "@/lib/providers";
import "./globals.css";

const geistSans = Geist({ variable: "--font-geist-sans", subsets: ["latin"] });

export const metadata: Metadata = {
  title: "用工合规 AI Agent · 让每一份劳动合同都经得起仲裁",
  description:
    "面向中小企业与劳动者的智能合规助手：上传合同逐条审查风险，劳动法问答带法条引用，赔偿金一键计算。",
};

export default function RootLayout({
  children,
}: {
  children: ReactNode;
}) {
  return (
    <html lang="zh-CN" className={`${geistSans.variable} h-full antialiased`}>
      <body className="min-h-full flex flex-col bg-background text-foreground">
        <Providers>
        <header className="sticky top-0 z-50 bg-[#081020]/90 backdrop-blur-md">
          <SiteNav />
        </header>
        <main className="flex-1 flex flex-col">{children}</main>
        <footer className="border-t border-white/10 bg-[#081020] py-6 text-center text-xs text-white/65">
          仅供学习研究，不构成法律意见 · 知识库覆盖 14 部劳动法规 / 678 条
        </footer>
        </Providers>
      </body>
    </html>
  );
}

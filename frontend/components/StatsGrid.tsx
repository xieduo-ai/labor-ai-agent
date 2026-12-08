"use client";

/**
 * 首页 STATS 5 卡 + Framer Motion 渐入动画
 * 对应评审「UI 与样式方案」第 4 行：Framer Motion / GSAP 动画与交互增强
 */
import { motion } from "framer-motion";

export interface StatItem {
  label: string;
  value: string;
  sub: string;
  tone: string;
}

export function StatsGrid({ items }: { items: StatItem[] }) {
  return (
    <div className="mt-10 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-5">
      {items.map((s, i) => (
        <motion.div
          key={s.label}
          initial={{ opacity: 0, y: 20 }}
          whileInView={{ opacity: 1, y: 0 }}
          viewport={{ once: true, margin: "-50px" }}
          transition={{ duration: 0.5, delay: i * 0.1 }}
          className="rounded-xl border border-white/10 bg-white/5 p-6 text-center"
        >
          <div className={`text-3xl font-bold ${s.tone}`}>{s.value}</div>
          <div className="mt-1 text-sm font-medium text-white/85">{s.label}</div>
          <div className="mt-1 text-xs text-white/45">{s.sub}</div>
        </motion.div>
      ))}
    </div>
  );
}

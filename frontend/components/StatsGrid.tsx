/**
 * 首页 STATS 5 卡 + 渐入动画。
 *
 * 动画用纯 CSS（globals.css 的 .stat-card），不再依赖 framer-motion：
 * 首页是 Lighthouse 审计页，原来每个卡片都挂一个 motion 组件，移动端光是
 * 这个库的解析与 hydrate 就占了约 230ms 主线程时间（TBT 280ms）。
 * 换成 CSS keyframes 后：服务端直出 HTML、零 JS 动画开销，
 * 且 .stat-card 已按 prefers-reduced-motion 做降级。
 */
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
        <div
          key={s.label}
          style={{ animationDelay: `${i * 80}ms` }}
          className="stat-card rounded-xl border border-white/10 bg-white/5 p-6 text-center"
        >
          <div className={`text-3xl font-bold ${s.tone}`}>{s.value}</div>
          <div className="mt-1 text-sm font-medium text-white/85">{s.label}</div>
          <div className="mt-1 text-xs text-white/65">{s.sub}</div>
        </div>
      ))}
    </div>
  );
}

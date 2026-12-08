// 轻量版 cn()：Tailwind 类名合并工具（shadcn/ui 标配）
import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

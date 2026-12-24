"use client";

import { useEffect, useRef, useState } from "react";

/**
 * 视频模态：在浏览器里用 <video> + <canvas> 抽帧，后端只收 JPEG。
 *
 * 为什么不走服务端：装 ffmpeg / opencv 会显著放大镜像，且抽帧本身是纯前端
 * 能力；放在浏览器里还有个副作用是「抽帧过程看得见」，演示时可直接讲解。
 *
 * 两处关键容错（都实测踩过）：
 * - 部分编码上 seek 到目标时间点会先拿到黑帧，所以画完要采样亮度，
 *   过暗就换一个时间点重试一次；仍失败则跳过该帧并如实告知，不拿黑图充数。
 * - duration 可能是 Infinity（某些 webm），此时直接降级提示，不无限等待。
 */

export interface FrameShot {
  /** 该帧在原视频中的秒数，用于界面上标注「第 N 秒画面」 */
  timepoint: number;
  blob: Blob;
  preview: string;
}

const MAX_SIDE = 1280;
const PREFERRED_FRAMES = 4;

function waitEvent(el: HTMLVideoElement, name: string, timeout: number): Promise<void> {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      cleanup();
      reject(new Error(`等待 ${name} 超时`));
    }, timeout);
    function cleanup() {
      clearTimeout(timer);
      el.removeEventListener(name, onOk);
      el.removeEventListener("error", onFail);
    }
    function onOk() {
      cleanup();
      resolve();
    }
    function onFail() {
      cleanup();
      reject(new Error("视频解码失败"));
    }
    el.addEventListener(name, onOk, { once: true });
    el.addEventListener("error", onFail, { once: true });
  });
}

/** 平均亮度，用来识别 seek 拿到的黑帧 */
function tooDark(ctx: CanvasRenderingContext2D, w: number, h: number): boolean {
  const { data } = ctx.getImageData(0, 0, w, h);
  let sum = 0;
  let n = 0;
  for (let i = 0; i < data.length; i += 4 * 97) {
    sum += (data[i] + data[i + 1] + data[i + 2]) / 3;
    n += 1;
  }
  return sum / Math.max(1, n) < 10;
}

async function grab(
  video: HTMLVideoElement,
  canvas: HTMLCanvasElement,
  t: number
): Promise<Blob> {
  video.currentTime = t;
  await waitEvent(video, "seeked", 5000);
  // 等一帧渲染，避免 drawImage 抓到上一帧
  await new Promise((r) => requestAnimationFrame(() => r(null)));

  const w = video.videoWidth;
  const h = video.videoHeight;
  if (!w || !h) throw new Error("读不到视频尺寸");

  const scale = Math.min(1, MAX_SIDE / Math.max(w, h));
  canvas.width = Math.round(w * scale);
  canvas.height = Math.round(h * scale);
  const ctx = canvas.getContext("2d");
  if (!ctx) throw new Error("浏览器不支持 canvas");
  ctx.drawImage(video, 0, 0, canvas.width, canvas.height);

  const blob = await new Promise<Blob | null>((res) => canvas.toBlob(res, "image/jpeg", 0.86));
  if (!blob) throw new Error("画面编码失败");
  if (tooDark(ctx, canvas.width, canvas.height)) throw new Error("抽到的是黑帧");
  return blob;
}

export async function extractFrames(
  file: File,
  count = PREFERRED_FRAMES
): Promise<{ shots: FrameShot[]; failed: number }> {
  const url = URL.createObjectURL(file);
  const video = document.createElement("video");
  const canvas = document.createElement("canvas");
  video.src = url;
  video.muted = true;
  video.playsInline = true;
  video.preload = "auto";
  const shots: FrameShot[] = [];
  let failed = 0;

  try {
    await waitEvent(video, "loadedmetadata", 8000);
    const duration = video.duration;
    if (!Number.isFinite(duration) || duration <= 0.2) {
      throw new Error("视频时长读取失败，请改用图片上传");
    }

    const step = duration / count;
    for (let i = 0; i < count; i += 1) {
      const base = step * (i + 0.5);
      let blob: Blob | null = null;
      // 第一次取中段；黑帧/失败时挪一点重试一次
      for (const t of [base, Math.min(duration - 0.05, base + step * 0.3)]) {
        try {
          blob = await grab(video, canvas, Math.max(0.05, t));
          break;
        } catch {
          blob = null;
        }
      }
      if (!blob) {
        failed += 1;
        continue;
      }
      shots.push({
        timepoint: Math.round(base * 10) / 10,
        blob,
        preview: URL.createObjectURL(blob),
      });
    }
  } finally {
    video.removeAttribute("src");
    video.load();
    URL.revokeObjectURL(url);
  }

  return { shots, failed };
}

export function VideoPicker({
  frames,
  onFrames,
  disabled,
}: {
  frames: FrameShot[];
  onFrames: (shots: FrameShot[]) => void;
  disabled?: boolean;
}) {
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const inputRef = useRef<HTMLInputElement | null>(null);
  // 卸载时释放缩略图地址，避免长会话里累积
  const previewsRef = useRef<string[]>([]);

  useEffect(() => {
    previewsRef.current = frames.map((f) => f.preview);
  }, [frames]);

  useEffect(() => {
    return () => {
      previewsRef.current.forEach((p) => URL.revokeObjectURL(p));
    };
  }, []);

  async function pick(file: File) {
    setBusy(true);
    setNote("正在抽帧…");
    try {
      const { shots, failed } = await extractFrames(file);
      onFrames(shots);
      if (shots.length === 0) {
        setNote("这段视频抽帧失败，请改用图片上传（或换一段视频）");
      } else {
        setNote(
          `抽出 ${shots.length} 帧` +
            (failed > 0 ? `，${failed} 帧过暗已跳过` : "") +
            `（第 ${shots.map((s) => s.timepoint).join(" / ")} 秒）`
        );
      }
    } catch (e) {
      setNote(e instanceof Error ? e.message : "抽帧失败，请改用图片上传");
      onFrames([]);
    } finally {
      setBusy(false);
      if (inputRef.current) inputRef.current.value = "";
    }
  }

  return (
    <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50/60 p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="text-sm font-medium text-slate-700">视频证据（浏览器内抽帧）</div>
        <label className="cursor-pointer rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-700 hover:border-worker hover:text-worker">
          {busy ? "抽帧中…" : "选择视频"}
          <input
            ref={inputRef}
            type="file"
            accept="video/*"
            className="sr-only"
            disabled={disabled || busy}
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) void pick(f);
            }}
          />
        </label>
      </div>

      {frames.length > 0 && (
        <ul className="mt-3 flex flex-wrap gap-2">
          {frames.map((f) => (
            <li key={`${f.timepoint}-${f.preview}`} className="w-24">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src={f.preview}
                alt={`第 ${f.timepoint} 秒画面`}
                className="h-16 w-24 rounded-md border border-slate-200 object-cover"
              />
              <div className="mt-1 text-center text-[11px] text-slate-500">
                第 {f.timepoint} 秒
              </div>
            </li>
          ))}
        </ul>
      )}

      {note && <p className="mt-2 text-[11px] leading-snug text-slate-500">{note}</p>}
    </div>
  );
}

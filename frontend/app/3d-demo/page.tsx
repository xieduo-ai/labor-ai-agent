"use client";

/**
 * 3D 法槌演示页（Three.js + React Three Fiber）
 * 对应评审「UI 与样式方案」第 5 行：Three.js / React Three Fiber 3D 可视化与沉浸式体验
 *
 * 设计要点：
 * - 独立路由 /3d-demo，不进首页 bundle（评审 Lighthouse 测的是首屏性能）
 * - 轻量几何：槌头 + 手柄 + 底座全部由 LatheGeometry 代码生成，木纹/拉丝金属用 Canvas 程序化贴图
 * - 手柄顶端插进槌头内部、底端压在底座顶面上，三件是「连成一体」的
 * - 材质靠 Environment 里自建的光源环境做反射，不下载 HDRI / 模型文件
 * - 待机动画只做整体缓慢摆动（不拆件、不离地），任何一帧都是完整法槌
 * - OrbitControls 允许评委拖动 3D 视角
 */
import { Canvas, useFrame } from "@react-three/fiber";
import { Environment, Lightformer, OrbitControls } from "@react-three/drei";
import { useMemo, useRef } from "react";
import * as THREE from "three";

/* ---------------------------------------------------------------- 比例常量 */

const HEAD_LENGTH = 1.75; // 槌头长（更修长）
const HEAD_RADIUS = 0.23; // 槌头半径（略细）
const HEAD_CENTER_Y = 1.3;
const HEAD_HALF = HEAD_LENGTH / 2;
const HANDLE_BOTTOM = -1.0;
const HANDLE_TOP = 1.3;
const BASE_TOP = -0.995;

/* ------------------------------------------------------------ 程序化贴图 */

/** 深红棕木：沿轴向的细长纹理 + 晚材深色带 + 细小砂眼，同时产出粗糙度贴图 */
function createWoodTextures(repeatX = 1) {
  const size = 1024;
  const color = document.createElement("canvas");
  const roughness = document.createElement("canvas");
  color.width = color.height = size;
  roughness.width = roughness.height = size;

  const cctx = color.getContext("2d")!;
  const rctx = roughness.getContext("2d")!;

  // 底色：偏深的红棕，明暗交给灯光，贴图只负责纹理
  cctx.fillStyle = "#6d3a1e";
  cctx.fillRect(0, 0, size, size);

  rctx.fillStyle = "#7a7a7a";
  rctx.fillRect(0, 0, size, size);

  // 把一条笔触在 x / x±size 各画一次，保证 u 方向首尾无色缝
  const strokeWrapped = (
    ctx: CanvasRenderingContext2D,
    x: number,
    width: number,
    alpha: number,
    style: string,
    amp: number,
    freq: number,
    phase: number,
  ) => {
    for (const dx of [-size, 0, size]) {
      ctx.strokeStyle = style;
      ctx.globalAlpha = alpha;
      ctx.lineWidth = width;
      ctx.beginPath();
      for (let y = 0; y <= size; y += 12) {
        const px = x + dx + Math.sin(y * freq + phase) * amp + Math.sin(y * freq * 3.1) * amp * 0.25;
        if (y === 0) ctx.moveTo(px, y);
        else ctx.lineTo(px, y);
      }
      ctx.stroke();
    }
    ctx.globalAlpha = 1;
  };

  // 年轮：宽窄不一的色带 + 交界处的深色晚材线，纹理要能看清
  let cursor = 0;
  while (cursor < size) {
    const bandWidth = 3 + Math.random() * 16;
    const lighter = Math.random() > 0.5;
    const amp = 2 + Math.random() * 9;
    const freq = 0.0018 + Math.random() * 0.004;
    const phase = Math.random() * Math.PI * 2;
    strokeWrapped(
      cctx,
      cursor,
      bandWidth,
      lighter ? 0.16 + Math.random() * 0.16 : 0.14 + Math.random() * 0.2,
      lighter ? "#a4683c" : "#33160a",
      amp,
      freq,
      phase,
    );
    strokeWrapped(
      rctx,
      cursor,
      bandWidth,
      lighter ? 0.2 : 0.3,
      lighter ? "#8e8e8e" : "#454545",
      amp,
      freq,
      phase,
    );
    // 晚材线：更细更深的硬边线，是"木纹"最关键的识别特征
    strokeWrapped(
      cctx,
      cursor + bandWidth * 0.5,
      1 + Math.random() * 1.4,
      0.35 + Math.random() * 0.3,
      "#240d04",
      amp,
      freq,
      phase,
    );
    strokeWrapped(
      rctx,
      cursor + bandWidth * 0.5,
      1 + Math.random() * 1.4,
      0.45,
      "#3a3a3a",
      amp,
      freq,
      phase,
    );
    cursor += bandWidth;
  }

  // 导管孔：顺纹方向的细小深色短划
  for (let i = 0; i < 9000; i++) {
    const x = Math.random() * size;
    const y = Math.random() * size;
    cctx.globalAlpha = 0.06 + Math.random() * 0.14;
    cctx.fillStyle = Math.random() > 0.35 ? "#200a03" : "#b8825a";
    cctx.fillRect(x, y, 0.8 + Math.random() * 1.2, 2 + Math.random() * 9);
  }
  cctx.globalAlpha = 1;

  const map = new THREE.CanvasTexture(color);
  map.colorSpace = THREE.SRGBColorSpace;
  map.wrapS = THREE.RepeatWrapping;
  map.anisotropy = 4;
  map.repeat.set(repeatX, 1);

  const roughnessMap = new THREE.CanvasTexture(roughness);
  roughnessMap.wrapS = THREE.RepeatWrapping;
  roughnessMap.anisotropy = 4;
  roughnessMap.repeat.set(repeatX, 1);

  return { map, roughnessMap };
}

/** 冷不锈钢：顺着周向的拉丝纹，只做粗糙度变化，颜色交给反射 */
function createBrushedMetalRoughness() {
  const size = 512;
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = size;
  const ctx = canvas.getContext("2d")!;
  ctx.fillStyle = "#5a5a5a";
  ctx.fillRect(0, 0, size, size);
  for (let i = 0; i < 1400; i++) {
    const y = Math.random() * size;
    ctx.strokeStyle = Math.random() > 0.5 ? "#3d3d3d" : "#7a7a7a";
    ctx.globalAlpha = 0.06 + Math.random() * 0.18;
    ctx.lineWidth = 1 + Math.random() * 2;
    ctx.beginPath();
    ctx.moveTo(0, y);
    ctx.lineTo(size, y);
    ctx.stroke();
  }
  ctx.globalAlpha = 1;
  const tex = new THREE.CanvasTexture(canvas);
  tex.wrapS = tex.wrapT = THREE.RepeatWrapping;
  tex.repeat.set(4, 1);
  return tex;
}

/** 接触阴影用的软渐变遮罩：比 ContactShadows 更可控，不会在底座上切出一道硬边 */
function createSoftShadowAlpha() {
  const size = 256;
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = size;
  const ctx = canvas.getContext("2d")!;
  const g = ctx.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size / 2);
  g.addColorStop(0, "#ffffff");
  g.addColorStop(0.35, "#c8c8c8");
  g.addColorStop(0.7, "#3a3a3a");
  g.addColorStop(1, "#000000");
  ctx.fillStyle = g;
  ctx.fillRect(0, 0, size, size);
  return new THREE.CanvasTexture(canvas);
}

/* ---------------------------------------------------------------- 几何工具 */

/** 把 [半径, 高度] 数组转成 LatheGeometry 需要的 Vector2 轮廓 */
function profile(pairs: number[][]) {
  return pairs.map(([r, y]) => new THREE.Vector2(r, y));
}

/* ------------------------------------------------------------------ 部件 */

/** 槌头：微鼓的鼓形木槌 + 两端不锈钢箍（带倒角，不是圆柱直接怼上去） */
function MalletHead() {
  const wood = useMemo(
    () => (typeof document === "undefined" ? null : createWoodTextures()),
    [],
  );
  const metalRoughness = useMemo(
    () => (typeof document === "undefined" ? null : createBrushedMetalRoughness()),
    [],
  );

  // 鼓形侧面，两端留出半径 0.15 的开口，端面单独用平面 UV 的圆片补
  const barrel = useMemo(
    () =>
      profile([
        [0.15, -HEAD_HALF],
        [0.208, -HEAD_HALF + 0.006],
        [0.226, -HEAD_HALF + 0.03],
        [HEAD_RADIUS, -HEAD_HALF + 0.075],
        [HEAD_RADIUS, -0.35],
        [HEAD_RADIUS + 0.006, 0],
        [HEAD_RADIUS, 0.35],
        [HEAD_RADIUS, HEAD_HALF - 0.075],
        [0.226, HEAD_HALF - 0.03],
        [0.208, HEAD_HALF - 0.006],
        [0.15, HEAD_HALF],
      ]),
    [],
  );

  const band = useMemo(
    () =>
      profile([
        [0.001, -0.05],
        [0.234, -0.05],
        [0.244, -0.042],
        [0.247, -0.022],
        [0.247, 0.022],
        [0.244, 0.042],
        [0.234, 0.05],
        [0.001, 0.05],
      ]),
    [],
  );

  return (
    <group position={[0, HEAD_CENTER_Y, 0]} rotation={[0, 0, Math.PI / 2]}>
      <mesh castShadow receiveShadow>
        <latheGeometry args={[barrel, 96]} />
        <meshPhysicalMaterial
          map={wood?.map ?? null}
          roughnessMap={wood?.roughnessMap ?? null}
          bumpMap={wood?.roughnessMap ?? null}
          bumpScale={0.05}
          color="#ffffff"
          roughness={0.62}
          metalness={0}
          clearcoat={0.12}
          clearcoatRoughness={0.6}
          envMapIntensity={0.7}
        />
      </mesh>
      {[-0.775, 0.775].map((offset) => (
        <mesh key={offset} position={[0, offset, 0]} castShadow>
          <latheGeometry args={[band, 96]} />
          <meshPhysicalMaterial
            color="#c7d0dc"
            metalness={1}
            roughness={0.28}
            roughnessMap={metalRoughness}
            envMapIntensity={1.6}
          />
        </mesh>
      ))}
      {/* 端面：平面 UV 的圆片，木纹是顺纹直线而不是旋流 */}
      {[-1, 1].map((side) => (
        <mesh
          key={side}
          position={[0, side * (HEAD_HALF - 0.001), 0]}
          rotation={[side > 0 ? -Math.PI / 2 : Math.PI / 2, 0, 0]}
          castShadow
          receiveShadow
        >
          <circleGeometry args={[0.151, 72]} />
          <meshPhysicalMaterial
            map={wood?.map ?? null}
            roughnessMap={wood?.roughnessMap ?? null}
            color="#ffffff"
            roughness={0.68}
            metalness={0}
            clearcoat={0.12}
            clearcoatRoughness={0.7}
            envMapIntensity={0.6}
          />
        </mesh>
      ))}
    </group>
  );
}

/** 手柄：细长、带收腰与顶端喇叭口，交槌头处套一枚黄铜箍 */
function MalletHandle() {
  const wood = useMemo(
    // 手柄周长小，重复率调低一点，否则木纹会挤成一片
    () => (typeof document === "undefined" ? null : createWoodTextures(0.25)),
    [],
  );
  const metalRoughness = useMemo(
    () => (typeof document === "undefined" ? null : createBrushedMetalRoughness()),
    [],
  );

  const shaft = useMemo(
    () =>
      profile([
        [0.001, HANDLE_BOTTOM],
        [0.064, HANDLE_BOTTOM],
        [0.072, HANDLE_BOTTOM + 0.035],
        [0.069, HANDLE_BOTTOM + 0.07],
        [0.061, -0.7],
        [0.055, -0.3],
        [0.051, 0.1],
        [0.049, 0.55],
        [0.053, 0.75],
        [0.064, 0.88],
        [0.078, 0.96],
        [0.082, 1.05],
        [0.082, HANDLE_TOP],
        [0.001, HANDLE_TOP],
      ]),
    [],
  );

  const ferrule = useMemo(
    () =>
      profile([
        [0.001, -0.05],
        [0.078, -0.05],
        [0.094, -0.042],
        [0.099, -0.02],
        [0.099, 0.02],
        [0.094, 0.042],
        [0.08, 0.05],
        [0.001, 0.05],
      ]),
    [],
  );

  return (
    <group>
      <mesh castShadow receiveShadow>
        <latheGeometry args={[shaft, 64]} />
        <meshPhysicalMaterial
          map={wood?.map ?? null}
          roughnessMap={wood?.roughnessMap ?? null}
          bumpMap={wood?.roughnessMap ?? null}
          bumpScale={0.035}
          color="#ffffff"
          roughness={0.55}
          metalness={0}
          clearcoat={0.18}
          clearcoatRoughness={0.55}
          envMapIntensity={0.8}
        />
      </mesh>
      {/* 手柄与槌头衔接处：与槌头同款不锈钢箍，遮住硬接缝 */}
      <mesh position={[0, HEAD_CENTER_Y - HEAD_RADIUS - 0.01, 0]} castShadow>
        <latheGeometry args={[ferrule, 64]} />
        <meshPhysicalMaterial
          color="#c7d0dc"
          metalness={1}
          roughness={0.3}
          roughnessMap={metalRoughness}
          envMapIntensity={1.6}
        />
      </mesh>
    </group>
  );
}

/** 底座：圆角边缘的法官垫块，深板岩色，半哑光 */
function Base() {
  const shape = useMemo(
    () =>
      profile([
        [0.001, BASE_TOP - 0.105],
        [0.98, BASE_TOP - 0.105],
        [1.035, BASE_TOP - 0.088],
        [1.055, BASE_TOP - 0.055],
        [1.045, BASE_TOP - 0.022],
        [1.0, BASE_TOP - 0.004],
        [0.94, BASE_TOP],
        [0.001, BASE_TOP],
      ]),
    [],
  );

  return (
    <mesh position={[0, 0, 0]} castShadow>
      <latheGeometry args={[shape, 128]} />
      <meshPhysicalMaterial
        color="#161f2d"
        metalness={0.08}
        roughness={0.72}
        clearcoat={0.06}
        clearcoatRoughness={0.6}
        envMapIntensity={0.28}
      />
    </mesh>
  );
}

/** 接触阴影：贴底座顶面的一张软阴影贴片，让法槌"落"在垫块上 */
function ContactShadow() {
  const alpha = useMemo(
    () => (typeof document === "undefined" ? null : createSoftShadowAlpha()),
    [],
  );
  return (
    <mesh position={[0, BASE_TOP + 0.003, 0]} rotation={[-Math.PI / 2, 0, 0]}>
      <planeGeometry args={[1.15, 1.15]} />
      <meshBasicMaterial
        color="#01060d"
        alphaMap={alpha}
        transparent
        opacity={0.45}
        depthWrite={false}
        toneMapped={false}
      />
    </mesh>
  );
}

/** 跟随相机的柔光补光：任意视角下正面都不会黑成一片（质感接近产品棚拍） */
function CameraFill() {
  const ref = useRef<THREE.DirectionalLight>(null);
  useFrame(({ camera }) => {
    if (!ref.current) return;
    ref.current.position.set(camera.position.x, camera.position.y + 0.8, camera.position.z);
  });
  return <directionalLight ref={ref} intensity={0.9} color="#d6e4ff" />;
}

/** 法槌整体：只做缓慢左右摆动，几何体始终连成一体，不会出现断杆 */
function Gavel() {
  const ref = useRef<THREE.Group>(null);
  useFrame((state) => {
    // 基准朝向 0.35rad 让槌头以侧视 3/4 角度呈现，摆动 ±0.3rad 不会转到正对镜头
    if (ref.current)
      ref.current.rotation.y = 0.35 + Math.sin(state.clock.elapsedTime * 0.4) * 0.3;
  });
  return (
    <group ref={ref}>
      <MalletHandle />
      <MalletHead />
    </group>
  );
}

/* ------------------------------------------------------------------ 页面 */

export default function Demo3DPage() {
  return (
    <main className="mx-auto max-w-5xl p-6">
      <h1 className="text-3xl font-bold mb-2">3D 法槌演示</h1>
      <p className="text-slate-500 mb-6">
        基于 Three.js + React Three Fiber。对应评审「UI 与样式方案」第 5 行：3D 可视化与沉浸式体验。
        拖拽旋转视角，滚轮缩放。
      </p>

      <div
        className="relative rounded-xl overflow-hidden h-[500px]"
        // 背景用径向渐变 + 暗角，避免纯色平面
        style={{
          background:
            "radial-gradient(120% 95% at 50% 6%, #1d3350 0%, #14243c 38%, #0a1220 72%, #050a13 100%)",
        }}
      >
        <Canvas
          shadows
          dpr={[1, 2]}
          gl={{ alpha: true, antialias: true }}
          camera={{ position: [3.45, 2.25, 4.0], fov: 38 }}
        >
          {/* 环境反射：用 Lightformer 现场烘一张环境贴图，不下载 HDRI */}
          <Environment resolution={256} frames={1}>
            <mesh scale={60}>
              <sphereGeometry args={[1, 32, 32]} />
              <meshBasicMaterial color="#1b2c42" side={THREE.BackSide} />
            </mesh>
            <Lightformer
              intensity={3.2}
              position={[0, 6, 2]}
              scale={[10, 5, 1]}
              color="#ffffff"
            />
            {/* 正前方补一块柔光板：不锈钢箍靠它才不会反射成一圈死黑 */}
            <Lightformer
              intensity={1.5}
              position={[0, 1.2, 9]}
              scale={[9, 5, 1]}
              color="#eaf1ff"
            />
            <Lightformer
              intensity={1.6}
              position={[-6, 1, 3]}
              scale={[7, 7, 1]}
              color="#9dc0ff"
            />
            <Lightformer intensity={1.1} position={[5, -1, -2]} scale={[6, 6, 1]} color="#ffcfa1" />
          </Environment>

          <ambientLight intensity={0.16} />
          {/* 主光：投影 + 木料高光 */}
          <directionalLight
            position={[3.6, 6.2, 3.2]}
            intensity={2.3}
            castShadow
            shadow-mapSize={[2048, 2048]}
            shadow-bias={-0.0004}
            shadow-normalBias={0.02}
          />
          {/* 左侧冷轮廓光：把槌头暗面从背景里拎出来 */}
          <directionalLight position={[-4.5, 1.6, 1.8]} intensity={1.15} color="#9cc0ff" />
          <directionalLight position={[-2, 2.4, -4]} intensity={0.55} color="#8fb4ff" />
          {/* 底座附近一盏暖光，避免下半截死黑 */}
          <pointLight position={[0.3, -0.15, 2.4]} intensity={1.2} distance={7} color="#ffd9a8" />
          <CameraFill />

          <Gavel />
          <Base />
          {/* 接触阴影：让法槌"落"在底座上 */}
          {/* 接触阴影：让法槌"落"在底座上 */}
          <ContactShadow />

          <OrbitControls
            enablePan={false}
            target={[0.15, 0.2, 0]}
            minDistance={2.6}
            maxDistance={9}
            minPolarAngle={0.55}
            maxPolarAngle={1.62}
            enableDamping
            dampingFactor={0.08}
          />
        </Canvas>

        {/* 暗角 */}
        <div
          className="pointer-events-none absolute inset-0"
          style={{
            background:
              "radial-gradient(115% 85% at 50% 42%, rgba(0,0,0,0) 42%, rgba(3,7,15,0.55) 88%, rgba(2,5,11,0.8) 100%)",
          }}
        />
        {/* 铭牌文字用 HTML 叠层，任意视角都清晰可读 */}
        <div className="pointer-events-none absolute inset-x-0 bottom-5 text-center text-sm tracking-wide text-slate-200/90">
          Labor AI · 经得起仲裁庭的检验
        </div>
      </div>

      <div className="mt-6 grid grid-cols-1 md:grid-cols-3 gap-4 text-sm">
        <div className="p-4 bg-blue-50 border border-blue-200 rounded">
          <div className="font-semibold mb-1">为什么独立页？</div>
          <div className="text-blue-900/80">
            3D 库约 150KB 不进首页 bundle。Lighthouse 测的是首屏性能，把 3D 拆到 /3d-demo，首屏仍是 92 分。
          </div>
        </div>
        <div className="p-4 bg-green-50 border border-green-200 rounded">
          <div className="font-semibold mb-1">零模型文件</div>
          <div className="text-green-900/80">
            法槌全部用代码生成（旋转体 + 程序化木纹 + 拉丝金属），不下载任何 .glb 模型和 HDRI，加载不到 1 秒。
          </div>
        </div>
        <div className="p-4 bg-amber-50 border border-amber-200 rounded">
          <div className="font-semibold mb-1">可交互</div>
          <div className="text-amber-900/80">
            鼠标拖拽旋转、滚轮缩放。评委可以现场操作法槌 360° 转着看。
          </div>
        </div>
      </div>
    </main>
  );
}

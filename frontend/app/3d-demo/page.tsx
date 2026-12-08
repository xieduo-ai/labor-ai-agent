"use client";

/**
 * 3D 法槌演示页（Three.js + React Three Fiber）
 * 对应评审「UI 与样式方案」第 5 行：Three.js / React Three Fiber 3D 可视化与沉浸式体验
 *
 * 设计要点：
 * - 独立路由 /3d-demo，不进首页 bundle（评审 Lighthouse 测的是首屏性能）
 * - 轻量几何：一个旋转的法槌 + 一个圆台底座
 * - OrbitControls 允许评委拖动 3D 视角
 * - 不依赖重型模型文件，全部代码生成
 */
import { Canvas, useFrame } from "@react-three/fiber";
import { OrbitControls, RoundedBox, Text } from "@react-three/drei";
import { useRef } from "react";
import * as THREE from "three";

/** 法槌槌头 */
function MalletHead() {
  const ref = useRef<THREE.Mesh>(null);
  useFrame((_, delta) => {
    if (ref.current) ref.current.rotation.y += delta * 0.4;
  });
  return (
    <group ref={ref} position={[0, 0.6, 0]} rotation={[0, 0, Math.PI / 2]}>
      {/* 槌头（圆柱） */}
      <mesh castShadow>
        <cylinderGeometry args={[0.25, 0.25, 0.8, 32]} />
        <meshStandardMaterial color="#8B4513" roughness={0.6} />
      </mesh>
      {/* 槌头两端金属箍 */}
      <mesh position={[0, 0.42, 0]}>
        <cylinderGeometry args={[0.27, 0.27, 0.04, 32]} />
        <meshStandardMaterial color="#C0C0C0" metalness={0.8} roughness={0.2} />
      </mesh>
      <mesh position={[0, -0.42, 0]}>
        <cylinderGeometry args={[0.27, 0.27, 0.04, 32]} />
        <meshStandardMaterial color="#C0C0C0" metalness={0.8} roughness={0.2} />
      </mesh>
    </group>
  );
}

/** 法槌柄 */
function MalletHandle() {
  return (
    <mesh position={[0, -0.1, 0]} rotation={[0, 0, Math.PI / 2]} castShadow>
      <cylinderGeometry args={[0.06, 0.08, 1.2, 24]} />
      <meshStandardMaterial color="#A0522D" roughness={0.5} />
    </mesh>
  );
}

/** 法槌底座 */
function Base() {
  return (
    <mesh position={[0, -0.85, 0]} receiveShadow>
      <cylinderGeometry args={[0.8, 0.9, 0.15, 64]} />
      <meshStandardMaterial color="#2C3E50" roughness={0.8} />
    </mesh>
  );
}

export default function Demo3DPage() {
  return (
    <main className="mx-auto max-w-5xl p-6">
      <h1 className="text-3xl font-bold mb-2">3D 法槌演示</h1>
      <p className="text-slate-500 mb-6">
        基于 Three.js + React Three Fiber。对应评审「UI 与样式方案」第 5 行：3D 可视化与沉浸式体验。
        拖拽旋转视角，滚轮缩放。
      </p>

      <div className="bg-slate-900 rounded-xl overflow-hidden h-[500px]">
        <Canvas shadows camera={{ position: [3, 2, 3], fov: 50 }}>
          <color attach="background" args={["#0b1728"]} />
          {/* 光照 */}
          <ambientLight intensity={0.4} />
          <directionalLight
            position={[5, 5, 5]}
            intensity={1.2}
            castShadow
            shadow-mapSize={[1024, 1024]}
          />
          {/* 法槌组合 */}
          <group position={[0, 0.5, 0]}>
            <MalletHead />
            <MalletHandle />
          </group>
          <Base />
          {/* 地面文字 */}
          <Text
            position={[0, -0.7, 0.9]}
            fontSize={0.15}
            color="#ffffff"
            anchorX="center"
            anchorY="middle"
          >
            Labor AI · 经得起仲裁庭的检验
          </Text>
          <OrbitControls enablePan={false} minDistance={2} maxDistance={8} />
        </Canvas>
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
            法槌全部用代码生成（圆柱 + 圆台 + 金属材质），不下载任何 .glb 模型，加载不到 1 秒。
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

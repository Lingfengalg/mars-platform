import { useState } from "react";
import {
  api,
  type PerceptionCandidate,
  type PerceptionCandidateResponse,
  type Scene,
} from "../api/client";

type Props = {
  scene: Scene;
  busy: boolean;
  isPreview: boolean;
  onSceneUpdated: (msg: string) => Promise<void>;
  onError: (err: string) => void;
};

export default function PerceptionCandidatePanel({
  scene,
  busy,
  isPreview,
  onSceneUpdated,
  onError,
}: Props) {
  const [calibrationMm, setCalibrationMm] = useState(210);
  const [result, setResult] = useState<PerceptionCandidateResponse | null>(null);
  const [loading, setLoading] = useState(false);

  async function handleSimulate(preset: "desk_three_items" | "supplement_stationery") {
    setLoading(true);
    onError("");
    try {
      const res = await api.simulateCandidates(preset, calibrationMm);
      setResult(res);
    } catch (e) {
      onError(e instanceof Error ? e.message : "视觉候选获取失败");
    } finally {
      setLoading(false);
    }
  }

  async function handleConfirmCandidate(cand: PerceptionCandidate) {
    setLoading(true);
    onError("");
    try {
      await api.createItem(scene.version, cand);
      setResult((prev) =>
        prev
          ? {
              ...prev,
              candidates: prev.candidates.filter(
                (c) => c.candidate_id !== cand.candidate_id,
              ),
            }
          : null,
      );
      await onSceneUpdated(
        `已确认并将「${cand.name}」（尺寸来源：${cand.measurement_source}，顶部留空 ${cand.clearance_above_mm} mm）建档入库。`,
      );
    } catch (e) {
      onError(e instanceof Error ? e.message : "候选物品入库失败");
    } finally {
      setLoading(false);
    }
  }

  return (
    <section className="panel perception-panel" aria-label="多视角感知与物品建档接口">
      <div className="panel-heading">
        <div>
          <div className="eyebrow">VGGT + SAM 3 + VOCABULARY BOTTLENECK</div>
          <h2>视觉感知候选与人工确认建档（方向 A / B 接口）</h2>
        </div>
        <span>观测候选绝不直接覆盖真实库存</span>
      </div>

      <div className="perception-controls">
        <label>
          标定参照边长 mm（A4 短边 210）
          <input
            type="number"
            min={10}
            max={2000}
            value={calibrationMm}
            onChange={(e) => setCalibrationMm(Number(e.target.value) || 210)}
          />
        </label>
        <button
          type="button"
          disabled={busy || loading}
          onClick={() => void handleSimulate("desk_three_items")}
        >
          导入桌面典型 3 件套候选（固定路由器 + 翻盖工具盒 + 高频耳机）
        </button>
        <button
          type="button"
          disabled={busy || loading}
          onClick={() => void handleSimulate("supplement_stationery")}
        >
          模拟补拍新增单件物品
        </button>
      </div>

      {result && (
        <div className="candidate-box">
          <div className="candidate-meta">
            <span>
              收敛识别词表：<strong>{result.extracted_categories.join("、")}</strong>
            </span>
            <span>
              TidyBot 静态背景过滤区域：{result.ignored_static_regions.length} 处（已排除层板与固定物重检）
            </span>
          </div>
          {result.candidates.length === 0 ? (
            <p className="muted">当前批次候选已全部确认入库。</p>
          ) : (
            <div className="candidate-grid">
              {result.candidates.map((c) => (
                <article key={c.candidate_id} className="candidate-card">
                  <div>
                    <strong>{c.name}</strong>
                    <span className="cand-conf">
                      置信度 {(c.confidence * 100).toFixed(0)}% · {c.suggested_category}
                    </span>
                    <small>
                      估算尺寸：{c.size.width} × {c.size.depth} × {c.size.height} mm · 频次：
                      {c.usage_freq} · 开盖留空：{c.clearance_above_mm} mm
                    </small>
                    <small className="cand-note">{c.notes}</small>
                  </div>
                  <button
                    className="primary"
                    type="button"
                    disabled={busy || loading || isPreview}
                    onClick={() => void handleConfirmCandidate(c)}
                  >
                    确认入库
                  </button>
                </article>
              ))}
            </div>
          )}
        </div>
      )}
    </section>
  );
}

import { useState } from "react";
import {
  api,
  type PreferenceRule,
  type RuleDraftResponse,
  type Scene,
} from "../api/client";

type Props = {
  scene: Scene;
  busy: boolean;
  isPreview: boolean;
  onSceneUpdated: (msg: string) => Promise<void>;
  onError: (err: string) => void;
};

const PRESET_NORMAL =
  "参考书不要动；耳机盒每天使用；相机收纳盒盖子要能打开，上方留空120mm";
const PRESET_CONFLICT =
  "相机收纳盒盖子要能打开，上方留空220mm；把耳机盒放在相机收纳盒上面";

export default function NaturalLanguagePanel({
  scene,
  busy,
  isPreview,
  onSceneUpdated,
  onError,
}: Props) {
  const [text, setText] = useState(PRESET_NORMAL);
  const [draft, setDraft] = useState<RuleDraftResponse | null>(null);
  const [selectedRuleIds, setSelectedRuleIds] = useState<Record<string, boolean>>({});
  const [loading, setLoading] = useState(false);

  async function handleInfer(customText?: string) {
    const queryText = (customText ?? text).trim();
    if (!queryText) return;
    if (customText) setText(customText);
    setLoading(true);
    onError("");
    try {
      const res = await api.inferRulesDraft({
        text: queryText,
        example_placements: [
          ["文具盒", "上层"],
          ["耳机盒", "上层"],
        ],
      });
      setDraft(res);
      const nextSel: Record<string, boolean> = {};
      for (const r of res.draft_rules) {
        // Default uncheck FORBIDDEN_STACK if it causes a conflict
        const inConflict = res.conflicts.some((c) => c.rule_ids.includes(r.id));
        nextSel[r.id] = !(inConflict && r.hardness === "SOFT");
      }
      setSelectedRuleIds(nextSel);
    } catch (e) {
      onError(e instanceof Error ? e.message : "规则解析失败");
    } finally {
      setLoading(false);
    }
  }

  async function handleConfirm() {
    if (!draft) return;
    setLoading(true);
    onError("");
    try {
      const chosen: PreferenceRule[] = draft.draft_rules.filter(
        (r) => selectedRuleIds[r.id],
      );
      await api.confirmRules(scene.version, chosen);
      setDraft(null);
      await onSceneUpdated(
        `已确认并写入 ${chosen.length} 条结构化规则（来源升格为 USER_CONFIRMED），物品属性已同步。`,
      );
    } catch (e) {
      onError(e instanceof Error ? e.message : "规则确认写入失败");
    } finally {
      setLoading(false);
    }
  }

  return (
    <section className="panel nl-panel" aria-label="自然语言偏好与规则引擎">
      <div className="panel-heading">
        <div>
          <div className="eyebrow">TIDYBOT SUMMARIZATION · QWEN3-VL INTERFACE</div>
          <h2>自然语言偏好归纳与冲突预检（方向 B / E 接口）</h2>
        </div>
        <span>
          当前已生效规则：
          {(scene.rules ?? []).filter((r) => r.source === "USER_CONFIRMED").length} 条
        </span>
      </div>

      <p className="muted">
        借鉴 TidyBot 两阶段归纳思想：先将口头要求与少量示例总结为人类可读的{" "}
        <code># Summary</code> 并收敛感知词表，再生成 <code>LLM_DRAFT</code>{" "}
        候选规则；必须经人工核对确认后才升格为 <code>USER_CONFIRMED</code>。
      </p>

      <div className="preset-bar">
        <button
          type="button"
          disabled={busy || loading}
          onClick={() => void handleInfer(PRESET_NORMAL)}
        >
          示例 1：正常复合要求（固定+常用+开盖留空）
        </button>
        <button
          type="button"
          disabled={busy || loading}
          onClick={() => void handleInfer(PRESET_CONFLICT)}
        >
          示例 2：触发净高与叠放冲突告警
        </button>
      </div>

      <div className="nl-input-row">
        <input
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="输入整理要求，如：路由器不要动；耳机每天使用；工具盒盖子要能打开，上方留空140mm"
        />
        <button
          className="primary"
          type="button"
          disabled={busy || loading || !text.trim()}
          onClick={() => void handleInfer()}
        >
          {loading ? "归纳中…" : "生成规则草稿"}
        </button>
      </div>

      {draft && (
        <div className="draft-box">
          <div className="draft-summary">
            <strong>{draft.summary}</strong>
            <span className="cache-badge">
              {draft.cache_hit ? "SQLite 缓存命中" : "新解析已缓存"} · 收敛词表：[
              {draft.extracted_categories.join("、")}]
            </span>
          </div>

          {draft.conflicts.length > 0 && (
            <div className="conflict-alert" role="alert">
              <strong>检测到 {draft.conflicts.length} 项约束冲突（请取消勾选冲突项或调整参数）：</strong>
              {draft.conflicts.map((c) => (
                <div key={c.conflict_id} className="conflict-item">
                  <p>{c.reason}</p>
                  <small>建议消解方式：{c.suggested_resolutions.join("；")}</small>
                </div>
              ))}
            </div>
          )}

          <div className="draft-rule-list">
            {draft.draft_rules.map((r) => (
              <label key={r.id} className="draft-rule-row">
                <input
                  type="checkbox"
                  checked={Boolean(selectedRuleIds[r.id])}
                  onChange={(e) =>
                    setSelectedRuleIds((prev) => ({
                      ...prev,
                      [r.id]: e.target.checked,
                    }))
                  }
                />
                <span className={`rule-tag ${r.hardness.toLowerCase()}`}>
                  {r.hardness === "HARD" ? "硬约束" : "软偏好"}
                </span>
                <span className="rule-tag draft">{r.source}</span>
                <strong>{r.constraint_type}</strong>
                <span>目标：{r.target_id}</span>
                <small>原文：「{r.raw_text}」</small>
              </label>
            ))}
          </div>

          <div className="draft-actions">
            <button
              className="primary"
              type="button"
              disabled={busy || loading || isPreview}
              onClick={() => void handleConfirm()}
            >
              确认采纳选中规则并同步属性（升格为 USER_CONFIRMED）
            </button>
            <button
              type="button"
              disabled={loading}
              onClick={() => setDraft(null)}
            >
              关闭草稿
            </button>
          </div>
        </div>
      )}

      {(scene.rules ?? []).length > 0 && (
        <div className="confirmed-rules">
          <strong>当前场景已生效规则：</strong>
          <div className="rule-chips">
            {(scene.rules ?? []).map((r) => (
              <span key={r.id} className="rule-chip">
                [{r.hardness}] {r.constraint_type} → {r.target_id}（{r.raw_text}）
              </span>
            ))}
          </div>
        </div>
      )}
    </section>
  );
}

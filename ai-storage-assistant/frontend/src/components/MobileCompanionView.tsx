import { useState } from "react";
import { api, type Item, type Plan, type Scene } from "../api/client";

type Props = {
  scene: Scene;
  plan: Plan | null;
  busy: boolean;
  onRefresh: () => Promise<void>;
  onGeneratePlan: () => Promise<void>;
  onSwitchToDesktop: () => void;
  onMessage: (msg: string) => void;
  onError: (err: string) => void;
};

export default function MobileCompanionView({
  scene,
  plan,
  busy,
  onRefresh,
  onGeneratePlan,
  onSwitchToDesktop,
  onMessage,
  onError,
}: Props) {
  const [checkedSteps, setCheckedSteps] = useState<Record<number, boolean>>({});
  const [quickRule, setQuickRule] = useState("");
  const [selectedFiles, setSelectedFiles] = useState<number>(0);
  const [search, setSearch] = useState("");

  const filteredItems: Item[] = scene.items.filter((i) =>
    `${i.name} ${i.category}`.includes(search.trim()),
  );

  async function handleQuickRuleSubmit() {
    if (!quickRule.trim()) return;
    try {
      const draft = await api.inferRulesDraft({
        text: quickRule,
        example_placements: [],
      });
      if (draft.draft_rules.length > 0) {
        await api.confirmRules(scene.version, draft.draft_rules);
        setQuickRule("");
        await onRefresh();
        onMessage(`移动端已录入并确认 ${draft.draft_rules.length} 条整理规则。`);
      } else {
        onError("未能从语句中匹配到当前场景的物品名称，请包含具体物品名。");
      }
    } catch (e) {
      onError(e instanceof Error ? e.message : "快捷规则提交失败");
    }
  }

  async function handleApplyFromMobile() {
    if (!plan) return;
    try {
      await api.apply(plan, scene.version);
      setCheckedSteps({});
      await onRefresh();
      onMessage("已在移动端完成全部整理步骤并更新库存位置！");
    } catch (e) {
      onError(e instanceof Error ? e.message : "确认执行失败");
    }
  }

  return (
    <div className="mobile-companion">
      <div className="mobile-card">
        <div className="eyebrow">MOBILE COMPANION · 手机现场采集与执行端</div>
        <h2>{scene.name}（v{scene.version}）</h2>
        <p className="muted">
          专为站在储物柜/书桌前手持操作设计：支持手机直接唤起相机环绕拍摄、口头/文字速记规则、看着步骤动手挪物品及日常取还。
        </p>
        <button type="button" onClick={onSwitchToDesktop}>
          返回桌面三维工作台
        </button>
      </div>

      <div className="mobile-card">
        <h3>1. 手机环绕拍照采集（对接 VGGT / SAM 3）</h3>
        <ul className="mobile-protocol">
          <li>保持物品静止，环绕正面与两侧拍 4–6 张重叠 &gt;60% 的照片</li>
          <li>画面内放一张 A4 纸（210×297 mm）或标定卡对齐真实毫米尺度</li>
          <li>拍高柜时上下各留 12.5% 余量，补一张俯拍看清层板顶面</li>
        </ul>
        <label className="mobile-upload-btn">
          唤起手机相机 / 选择多视角照片
          <input
            type="file"
            accept="image/*"
            multiple
            capture="environment"
            onChange={(e) => setSelectedFiles(e.target.files?.length ?? 0)}
          />
        </label>
        {selectedFiles > 0 && (
          <p className="muted">
            已选择 {selectedFiles} 张照片 · 可在桌面端或通过候选模拟接口核对尺寸后入库。
          </p>
        )}
      </div>

      <div className="mobile-card">
        <h3>2. 现场口头/文字规则速记</h3>
        <div className="mobile-row">
          <input
            value={quickRule}
            onChange={(e) => setQuickRule(e.target.value)}
            placeholder="如：耳机盒每天使用；参考书不要动"
          />
          <button
            className="primary"
            type="button"
            disabled={busy || !quickRule.trim()}
            onClick={() => void handleQuickRuleSubmit()}
          >
            录入规则
          </button>
        </div>
      </div>

      <div className="mobile-card">
        <div className="panel-heading">
          <h3>3. 柜前分步动手整理指引</h3>
          <button
            className="primary"
            type="button"
            disabled={busy}
            onClick={() => void onGeneratePlan()}
          >
            生成步骤
          </button>
        </div>
        {!plan ? (
          <p className="muted">点击「生成步骤」获取包含先后腾挪依赖的整理清单。</p>
        ) : (plan.steps ?? []).length === 0 ? (
          <p className="muted">当前布局已满足全部约束，无需搬动任何物品。</p>
        ) : (
          <>
            <div className="mobile-steps">
              {(plan.steps ?? []).map((s) => (
                <label key={s.step_index} className="mobile-step-item">
                  <input
                    type="checkbox"
                    checked={Boolean(checkedSteps[s.step_index])}
                    onChange={(e) =>
                      setCheckedSteps((prev) => ({
                        ...prev,
                        [s.step_index]: e.target.checked,
                      }))
                    }
                  />
                  <div>
                    <strong>
                      步骤 {s.step_index}：{s.item_name}（
                      {s.action === "move_to_buffer" ? "先移至临时区" : "移至目标位"}）
                    </strong>
                    <small>
                      从 {s.from_desc} → {s.to_desc}
                    </small>
                    <small className="muted">{s.reason}</small>
                  </div>
                </label>
              ))}
            </div>
            <button
              className="primary wide"
              type="button"
              disabled={busy}
              onClick={() => void handleApplyFromMobile()}
            >
              我已按步骤完成摆放 · 更新真实库存
            </button>
          </>
        )}
      </div>

      <div className="mobile-card">
        <h3>4. 日常随手查物与取还（共 {scene.items.length} 件）</h3>
        <input
          className="mobile-search"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="搜索物品名称或分类…"
        />
        <div className="mobile-item-list">
          {filteredItems.map((item) => (
            <div key={item.id} className="mobile-item-row">
              <div>
                <strong>{item.name}</strong>
                <small>
                  {item.status === "stored" ? "在库" : "已取出"} · 频次:{item.usage_freq} · 留空:
                  {item.clearance_above_mm}mm
                </small>
              </div>
              <button
                type="button"
                disabled={busy || (!item.movable && item.status === "stored")}
                onClick={async () => {
                  try {
                    await api.inventory(item, scene.version);
                    await onRefresh();
                  } catch (e) {
                    onError(e instanceof Error ? e.message : "操作失败");
                  }
                }}
              >
                {item.status === "stored" ? "取出" : "归还"}
              </button>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

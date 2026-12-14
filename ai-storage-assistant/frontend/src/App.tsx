import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  api,
  type InventoryEvent,
  type Plan,
  type PlanAlgorithm,
  type PlanMode,
  type Scene,
  type SceneLibrary,
  type SceneSummary,
} from "./api/client";
import MobileCompanionView from "./components/MobileCompanionView";
import NaturalLanguagePanel from "./components/NaturalLanguagePanel";
import PerceptionCandidatePanel from "./components/PerceptionCandidatePanel";
import SceneViewer from "./components/SceneViewer";
import { categoryColors } from "./geometry";

const initialStructure = {
  rows: 2,
  columns: 2,
  width: 900,
  depth: 400,
  height: 800,
  board: 18,
  divider: 18,
};
type StructureField = keyof typeof initialStructure;

export default function App() {
  const [scene, setScene] = useState<Scene | null>(null);
  const [events, setEvents] = useState<InventoryEvent[]>([]);
  const [plan, setPlan] = useState<Plan | null>(null);
  const [preview, setPreview] = useState(false);
  const [selectedId, setSelectedId] = useState("camera");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [query, setQuery] = useState("");
  const [confirmApply, setConfirmApply] = useState(false);
  const [structure, setStructure] = useState(initialStructure);
  const [library, setLibrary] = useState<SceneLibrary | null>(null);
  const [planMode, setPlanMode] = useState<PlanMode>("access_first");
  const [planAlgo, setPlanAlgo] = useState<PlanAlgorithm>("greedy-shelf-v1");
  const [uiMode, setUiMode] = useState<"desktop" | "mobile">("desktop");

  const select = useCallback((id: string) => setSelectedId(id), []);

  useEffect(() => {
    document.body.classList.toggle("mobile-mode", uiMode === "mobile");
  }, [uiMode]);

  async function refresh() {
    const [next, history] = await Promise.all([api.library(), api.events()]);
    setLibrary(next);
    setScene(next.active);
    setEvents(history);
    setPlan(null);
    setPreview(false);
    setConfirmApply(false);
  }

  useEffect(() => {
    let active = true;
    Promise.all([api.library(), api.events()])
      .then(([next, history]) => {
        if (active) {
          setLibrary(next);
          setScene(next.active);
          setEvents(history);
        }
      })
      .catch(() => {
        if (active) setError("后端尚未连接。请启动 127.0.0.1:8000 后重试。");
      });
    return () => {
      active = false;
    };
  }, []);

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    setMessage("");
    try {
      await action();
    } catch (e) {
      setError(e instanceof Error ? e.message : "操作失败，请刷新后重试");
    } finally {
      setBusy(false);
    }
  }

  function updateStructure(field: StructureField, raw: string) {
    const parsed = raw === "" ? 0 : Math.trunc(Number(raw));
    setStructure((current) => ({
      ...current,
      [field]: Number.isFinite(parsed) ? parsed : 0,
    }));
  }

  async function buildStructure(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    await run(async () => {
      const created = await api.createScene({
        name: `结构柜 · ${structure.rows} 层 × ${structure.columns} 列`,
        ...structure,
      });
      const next = await api.library();
      setLibrary(next);
      setScene(created.scene);
      setPlan(null);
      setPreview(false);
      setConfirmApply(false);
      setSelectedId(created.scene.items[0]?.id ?? "");
      const skipped = created.skipped_item_ids.length
        ? `；${created.skipped_item_ids.length} 件物品放不下未迁入（${created.skipped_item_ids.join("、")}）`
        : "";
      setMessage(
        `已创建场景「${created.scene.name}」并加入场景库：${created.scene.shelves.length} 层 × ${created.scene.shelves[0].columns} 列，${created.scene.items.length} 件物品已重新摆放${skipped}。`,
      );
    });
  }

  async function activateScene(summary: SceneSummary) {
    await run(async () => {
      if (!library) return;
      await api.activate(summary.id, library.active.version);
      await refresh();
      setMessage(`已切换到「${summary.name}」，可以基于该场景生成收纳建议。`);
    });
  }

  async function generatePlan(overrideMode?: PlanMode) {
    await run(async () => {
      if (!scene) return;
      if (library && scene.id !== library.active.id) {
        setMessage("当前显示的是场景预览，请先在场景库中切换到此场景，再生成建议。");
        return;
      }
      const modeToUse = overrideMode ?? planMode;
      if (overrideMode) setPlanMode(overrideMode);
      const result = await api.plan(scene.version, modeToUse, planAlgo);
      setPlan(result);
      setPreview(result.status === "FEASIBLE");
      setConfirmApply(false);
    });
  }

  function exitPreview() {
    if (!library) return;
    setScene(library.active);
    setPlan(null);
    setPreview(false);
    setConfirmApply(false);
    setSelectedId("");
  }

  const selected = scene?.items.find((i) => i.id === selectedId);
  const isPreview = Boolean(
    scene && library && scene.id !== library.active.id,
  );
  const shown =
    scene?.items.filter((i) =>
      `${i.name} ${i.category}`.includes(query.trim()),
    ) ?? [];
  const stored = scene?.items.filter((i) => i.status === "stored").length ?? 0;
  const proposed = preview && plan?.status === "FEASIBLE" ? plan : null;

  return (
    <>
      <header className="topbar">
        <div className="brand">
          <span className="brand-mark" aria-hidden="true">
            ▦
          </span>
          <div>
            <strong>MARS 智能收纳工作台</strong>
            <span>MULTIMODAL PERCEPTION &amp; 3D STORAGE PLANNING</span>
          </div>
        </div>
        <nav aria-label="终端模式切换" className="mode-switch">
          <button
            type="button"
            className={uiMode === "desktop" ? "chosen" : ""}
            onClick={() => setUiMode("desktop")}
          >
            桌面三维工作台
          </button>
          <button
            type="button"
            className={uiMode === "mobile" ? "chosen" : ""}
            onClick={() => setUiMode("mobile")}
          >
            手机采集与执行端（PWA 伴侣）
          </button>
        </nav>
        <div className="connection">
          <i className={scene ? "online" : ""} />
          {scene ? "本地服务已连接" : "等待后端连接"}
        </div>
      </header>
      <main>
        {error && (
          <div className="notice error" role="alert">
            {error}
          </div>
        )}
        {message && (
          <div className="notice" role="status">
            {message}
          </div>
        )}

        {!scene ? (
          <section className="empty">
            <h2>{error ? "暂时无法加载场景" : "正在读取场景…"}</h2>
            <p>启动后端后点击“刷新场景”。不会用假数据掩盖连接失败。</p>
          </section>
        ) : uiMode === "mobile" ? (
          <MobileCompanionView
            scene={scene}
            plan={plan}
            busy={busy}
            onRefresh={refresh}
            onGeneratePlan={() => generatePlan()}
            onSwitchToDesktop={() => setUiMode("desktop")}
            onMessage={setMessage}
            onError={setError}
          />
        ) : (
          <>
            <section className="page-heading">
              <div>
                <div className="eyebrow">空间实验室 / WORKSPACE 01</div>
                <h1>{scene.name}</h1>
                <p>
                  全流程闭环：手机多视角采集 → 视觉候选确认 → 自然语言规则归纳与冲突预检 →
                  双模式规划与分步搬移 → 确认落库。
                </p>
              </div>
              <button disabled={busy} onClick={() => void run(refresh)}>
                刷新场景
              </button>
            </section>
            <div className="sample-banner">
              {isPreview ? (
                <>
                  <span>场景预览</span>预览中的场景尚未切换，当前库存场景仍是「
                  {library?.active.name}」；此状态下不会写入库存。
                </>
              ) : scene.source === "user" ? (
                <>
                  <span>结构场景</span>
                  当前场景由结构建模生成，物品位置为重新摆放的副本；其他场景仍保留在场景库。
                </>
              ) : (
                <>
                  <span>全链路研发基线</span>已打通感知候选、TidyBot
                  式自然语言规则与双模式规划接口 · 绿色半透明盒表示顶部开盖预留净空
                </>
              )}
            </div>

            {library && (
              <section className="library panel" aria-label="场景库">
                <div className="panel-heading">
                  <h2>场景库</h2>
                  <span>
                    {library.library.length} 个场景 · 切换不会覆盖原场景库存
                  </span>
                </div>
                <div className="library-list">
                  {library.library.map((record) => {
                    const current = record.id === library.active.id;
                    const previewing = !current && record.id === scene.id;
                    return (
                      <article
                        key={record.id}
                        className={`scene-card${current ? " current" : ""}${
                          previewing ? " previewing" : ""
                        }`}
                      >
                        <div className="scene-card-copy">
                          <strong>{record.name}</strong>
                          <small>
                            {record.shelves} 层 × {record.columns} 列 ·{" "}
                            {record.items} 件物品 · v{record.version}
                          </small>
                        </div>
                        {current ? (
                          isPreview ? (
                            <button disabled={busy} onClick={exitPreview}>
                              返回当前场景
                            </button>
                          ) : (
                            <span className="scene-badge">当前场景</span>
                          )
                        ) : (
                          <button
                            disabled={busy}
                            onClick={() => void activateScene(record)}
                          >
                            切换到此场景
                          </button>
                        )}
                      </article>
                    );
                  })}
                </div>
              </section>
            )}

            <div className="workspace">
              <aside className="inventory panel">
                <div className="panel-heading">
                  <h2>物品清单</h2>
                  <span>{scene.items.length} 件</span>
                </div>
                <label className="search">
                  <span className="sr-only">搜索物品</span>
                  <input
                    value={query}
                    onChange={(e) => setQuery(e.target.value)}
                    placeholder="搜索名称或分类"
                  />
                </label>
                <div className="inventory-summary">
                  在库 {stored} <span>取出 {scene.items.length - stored}</span>
                </div>
                <div className="item-list">
                  {shown.length === 0 && (
                    <p className="no-results">没有匹配的物品</p>
                  )}
                  {shown.map((item) => (
                    <button
                      key={item.id}
                      className={`item-row ${selectedId === item.id ? "selected" : ""}`}
                      aria-pressed={selectedId === item.id}
                      onClick={() => setSelectedId(item.id)}
                    >
                      <span
                        className="item-swatch"
                        style={{
                          background:
                            categoryColors[item.category] ?? "#a5aba9",
                        }}
                      />
                      <span>
                        <strong>{item.name}</strong>
                        <small>
                          {item.category} ·{" "}
                          {item.status === "stored" ? "在库" : "已取出"}
                          {item.usage_freq === "high" ? " · 高频" : ""}
                          {item.clearance_above_mm > 0
                            ? ` · 留空${item.clearance_above_mm}mm`
                            : ""}
                        </small>
                      </span>
                      {!item.movable && <span className="locked">固定</span>}
                    </button>
                  ))}
                </div>
                <div className="inventory-foot">
                  数据版本 v{scene.version}
                  <br />
                  单位 mm · 物品均为简化包围盒
                </div>
              </aside>

              <section className="scene-panel panel" aria-label="空间预览">
                <div className="scene-toolbar">
                  <div className="segmented">
                    <button
                      className={!preview ? "chosen" : ""}
                      onClick={() => setPreview(false)}
                      aria-pressed={!preview}
                    >
                      当前布局
                    </button>
                    <button
                      className={preview ? "chosen" : ""}
                      disabled={!plan || plan.status !== "FEASIBLE"}
                      onClick={() => setPreview(true)}
                      aria-pressed={preview}
                    >
                      建议布局
                    </button>
                  </div>
                  <span>3D / 毫米 · 半透明框=开盖活动空间</span>
                </div>
                <div className="canvas-wrap">
                  <SceneViewer
                    scene={scene}
                    plan={proposed}
                    selectedId={selectedId}
                    onSelect={select}
                  />
                  <div className="view-label">
                    {preview
                      ? `方案预览（${plan?.mode === "min_move" ? "整理少搬动" : "日常取用优先"}）· 尚未更改库存`
                      : "当前记录 · 可点击物品查看或编辑属性"}
                  </div>
                  <div className="view-controls">
                    拖动旋转 · 滚轮缩放 · 左侧清单或下方搬移步骤可联动高亮
                  </div>
                </div>
                <div className="scene-caption">
                  <span>
                    <i style={{ background: "#699d89" }} />
                    学习
                  </span>
                  <span>
                    <i style={{ background: "#7f9bb9" }} />
                    数码
                  </span>
                  <span>
                    <i style={{ background: "#c6a76f" }} />
                    生活
                  </span>
                  <span className="caption-end">
                    {scene.shelves.length} 层 · {scene.shelves[0].columns} 列 ·{" "}
                    {Math.max(...scene.shelves.map((s) => s.size.width))} ×{" "}
                    {Math.max(...scene.shelves.map((s) => s.size.depth))} mm /
                    层
                  </span>
                </div>
              </section>

              <aside className="details panel">
                <div className="panel-heading">
                  <h2>物品详情与功能空间</h2>
                  <span>来源可追溯</span>
                </div>
                {selected ? (
                  <>
                    <div className="detail-category">
                      {selected.category}（分类来源：{selected.category_source}）
                    </div>
                    <h3>{selected.name}</h3>
                    <p className="muted">
                      尺寸来源：{selected.measurement_source} / ID: {selected.id}
                    </p>
                    <dl>
                      <div>
                        <dt>尺寸 / 宽 × 深 × 高</dt>
                        <dd>
                          {selected.size.width} × {selected.size.depth} ×{" "}
                          {selected.size.height} mm
                        </dd>
                      </div>
                      <div>
                        <dt>
                          {selected.status === "stored"
                            ? "当前记录位置"
                            : "原归还位置（可能被占用）"}
                        </dt>
                        <dd>
                          {
                            scene.shelves.find(
                              (s) => s.id === selected.placement.shelf_id,
                            )?.name
                          }{" "}
                          · x {selected.placement.x} / y {selected.placement.y}
                        </dd>
                      </div>
                      <div>
                        <dt>日常使用频次与顶部开盖留空</dt>
                        <dd className="attr-inline">
                          <select
                            disabled={busy || isPreview}
                            value={selected.usage_freq}
                            onChange={(e) =>
                              void run(async () => {
                                await api.updateAttributes(
                                  selected.id,
                                  scene.version,
                                  {
                                    usage_freq: e.target.value as
                                      | "high"
                                      | "medium"
                                      | "low",
                                  },
                                );
                                await refresh();
                                setMessage(`已更新「${selected.name}」的使用频次。`);
                              })
                            }
                          >
                            <option value="high">高频（每日使用）</option>
                            <option value="medium">中频（常规）</option>
                            <option value="low">低频（偶尔/背景）</option>
                          </select>
                          <button
                            type="button"
                            disabled={busy || isPreview}
                            onClick={() =>
                              void run(async () => {
                                const nextClearance =
                                  selected.clearance_above_mm > 0 ? 0 : 120;
                                await api.updateAttributes(
                                  selected.id,
                                  scene.version,
                                  { clearance_above_mm: nextClearance },
                                );
                                await refresh();
                                setMessage(
                                  nextClearance > 0
                                    ? `已为「${selected.name}」开启顶部 120 mm 开盖留空包络。`
                                    : `已取消「${selected.name}」的顶部开盖留空。`,
                                );
                              })
                            }
                          >
                            {selected.clearance_above_mm > 0
                              ? `留空 ${selected.clearance_above_mm}mm (点击取消)`
                              : "设为需开盖(+120mm)"}
                          </button>
                        </dd>
                      </div>
                    </dl>
                    {proposed?.placements[selected.id] && (
                      <p className="proposal-position">
                        建议：
                        {
                          scene.shelves.find(
                            (s) =>
                              s.id ===
                              proposed.placements[selected.id].shelf_id,
                          )?.name
                        }{" "}
                        · x {proposed.placements[selected.id].x} / y{" "}
                        {proposed.placements[selected.id].y}
                      </p>
                    )}
                    <button
                      className="wide"
                      disabled={
                        busy || isPreview || selected.status !== "stored"
                      }
                      onClick={() =>
                        void run(async () => {
                          await api.lock(selected, scene.version);
                          await refresh();
                          setMessage("已更新可移动性，旧方案已清除。");
                        })
                      }
                    >
                      {selected.movable ? "设为固定物品" : "允许移动此物品"}
                    </button>
                    <button
                      className="wide primary"
                      disabled={
                        busy ||
                        isPreview ||
                        (!selected.movable && selected.status === "stored")
                      }
                      onClick={() =>
                        void run(async () => {
                          await api.inventory(selected, scene.version);
                          await refresh();
                          setMessage("取还记录已保存。");
                        })
                      }
                    >
                      {selected.status === "stored" ? "记录取出" : "归还原位"}
                    </button>
                  </>
                ) : (
                  <p className="helper">从清单选择物品以查看详情。</p>
                )}
              </aside>
            </div>

            <NaturalLanguagePanel
              scene={scene}
              busy={busy}
              isPreview={isPreview}
              onSceneUpdated={async (msg) => {
                await refresh();
                setMessage(msg);
              }}
              onError={setError}
            />

            <PerceptionCandidatePanel
              scene={scene}
              busy={busy}
              isPreview={isPreview}
              onSceneUpdated={async (msg) => {
                await refresh();
                setMessage(msg);
              }}
              onError={setError}
            />

            <section className="structure panel" aria-label="结构建模">
              <div className="structure-copy">
                <div className="eyebrow">CABINET BUILDER</div>
                <h2>参数化柜体结构建模</h2>
                <p>
                  输入柜体外部尺寸与层列数，生成带竖向隔板的新场景并加入场景库。当前场景不会被覆盖。
                </p>
              </div>
              <form
                className="structure-form"
                onSubmit={(event) => void buildStructure(event)}
              >
                <label>
                  行数
                  <input
                    type="number"
                    min={1}
                    max={10}
                    step={1}
                    value={structure.rows}
                    onChange={(e) => updateStructure("rows", e.target.value)}
                  />
                </label>
                <label>
                  列数
                  <input
                    type="number"
                    min={1}
                    max={4}
                    step={1}
                    value={structure.columns}
                    onChange={(e) =>
                      updateStructure("columns", e.target.value)
                    }
                  />
                </label>
                <label>
                  外宽 mm
                  <input
                    type="number"
                    min={1}
                    max={10000}
                    step={1}
                    value={structure.width}
                    onChange={(e) => updateStructure("width", e.target.value)}
                  />
                </label>
                <label>
                  外深 mm
                  <input
                    type="number"
                    min={1}
                    max={10000}
                    step={1}
                    value={structure.depth}
                    onChange={(e) => updateStructure("depth", e.target.value)}
                  />
                </label>
                <label>
                  外高 mm
                  <input
                    type="number"
                    min={1}
                    max={10000}
                    step={1}
                    value={structure.height}
                    onChange={(e) => updateStructure("height", e.target.value)}
                  />
                </label>
                <label>
                  板厚 mm
                  <input
                    type="number"
                    min={0}
                    max={100}
                    step={1}
                    value={structure.board}
                    onChange={(e) => updateStructure("board", e.target.value)}
                  />
                </label>
                <label>
                  隔板厚 mm
                  <input
                    type="number"
                    min={0}
                    max={100}
                    step={1}
                    value={structure.divider}
                    onChange={(e) =>
                      updateStructure("divider", e.target.value)
                    }
                  />
                </label>
                <button className="primary" type="submit" disabled={busy}>
                  生成结构场景
                </button>
              </form>
            </section>

            <div className="bottom-grid">
              <section className="planning panel">
                <div>
                  <div className="eyebrow">
                    MULTI-OBJECTIVE PLANNER &amp; RUNNING BUFFERS（方向 C 接口）
                  </div>
                  <h2>协同规划与分步搬移生成</h2>
                  <p>
                    支持「日常取用优先（高频靠前）」与「整理少搬动」双方案对比，并输出考虑占位阻塞的动手步骤。
                  </p>
                </div>
                <div className="planner-controls">
                  <select
                    value={planMode}
                    disabled={busy || isPreview}
                    onChange={(e) => setPlanMode(e.target.value as PlanMode)}
                  >
                    <option value="access_first">偏好模式：日常取用优先</option>
                    <option value="min_move">偏好模式：整理少搬动</option>
                  </select>
                  <select
                    value={planAlgo}
                    disabled={busy || isPreview}
                    onChange={(e) =>
                      setPlanAlgo(e.target.value as PlanAlgorithm)
                    }
                  >
                    <option value="greedy-shelf-v1">算法：规则增强贪心基线</option>
                    <option value="cpsat-interface-v1">
                      算法：OR-Tools CP-SAT 接口预留
                    </option>
                  </select>
                  <button
                    className="primary"
                    disabled={busy || isPreview}
                    onClick={() => void generatePlan()}
                  >
                    {busy ? "处理中…" : "生成收纳建议与步骤"}
                  </button>
                </div>
                {isPreview && (
                  <p className="plan-hint">
                    预览场景：先在场景库中切换到此场景，才能基于它生成建议。
                  </p>
                )}
                {plan && (
                  <div className="plan-result" role="status">
                    <strong>
                      {plan.status === "FEASIBLE"
                        ? `找到几何可行布局 · ${plan.moved_count} 件物品改变位置 · 共 ${(plan.steps ?? []).length} 步操作`
                        : "未找到满足全部硬约束的完整方案，请检查开盖净空或物品尺寸"}
                    </strong>
                    {plan.notes.map((n, i) => (
                      <p key={i}>{n}</p>
                    ))}
                    {(plan.steps ?? []).length > 0 && (
                      <div className="steps-box">
                        <strong>可执行搬移顺序（点击步骤可在 3D 视图高亮对应物品）：</strong>
                        <ol className="steps-list">
                          {(plan.steps ?? []).map((s) => (
                            <li
                              key={s.step_index}
                              onClick={() => setSelectedId(s.item_id)}
                            >
                              <span className="step-badge">
                                {s.action === "move_to_buffer"
                                  ? "暂存缓冲"
                                  : `步骤 ${s.step_index}`}
                              </span>
                              <strong>{s.item_name}</strong>：{s.from_desc} →{" "}
                              {s.to_desc}
                              <small>（{s.reason}）</small>
                            </li>
                          ))}
                        </ol>
                      </div>
                    )}
                    {plan.status === "FEASIBLE" && (
                      <>
                        <label className="confirm">
                          <input
                            type="checkbox"
                            checked={confirmApply}
                            onChange={(e) => setConfirmApply(e.target.checked)}
                          />
                          我已按建议实际摆放物品，并核对拿取与稳定性
                        </label>
                        <button
                          disabled={busy || isPreview || !confirmApply}
                          onClick={() =>
                            void run(async () => {
                              await api.apply(plan, scene.version);
                              await refresh();
                              setMessage("已将执行后的布局记入库存。");
                            })
                          }
                        >
                          确认执行并更新记录
                        </button>
                      </>
                    )}
                  </div>
                )}
              </section>

              <section className="activity panel">
                <div className="panel-heading">
                  <h2>最近操作</h2>
                  <span>SQLite 事务与幂等日志</span>
                </div>
                {events.length === 0 ? (
                  <p className="muted">
                    还没有操作记录。生成建议不会修改库存。
                  </p>
                ) : (
                  <ul>
                    {events.slice(0, 6).map((event) => (
                      <li key={event.request_id}>
                        <span>
                          {event.operation.action === "activate_scene"
                            ? `切换场景 · ${
                                library?.library.find(
                                  (record) =>
                                    record.id === event.operation.scene_id,
                                )?.name ?? event.operation.scene_id
                              }`
                            : event.operation.route === "inventory"
                              ? `${event.operation.action === "take" ? "取出" : "归还"} · ${scene.items.find((i) => i.id === event.operation.item_id)?.name ?? event.operation.item_id}`
                              : event.operation.route === "rules/confirm"
                                ? "确认自然语言规则"
                                : event.operation.route === "items/create"
                                  ? "确认候选物品入库"
                                  : event.operation.route?.startsWith("apply/")
                                    ? "确认收纳布局"
                                    : "更新物品属性/锁定"}
                        </span>
                        <time>
                          {new Date(event.created_at).toLocaleTimeString(
                            "zh-CN",
                            { hour12: false },
                          )}
                        </time>
                      </li>
                    ))}
                  </ul>
                )}
              </section>
            </div>
          </>
        )}
        <footer>
          MARS 多模态感知与三维重建智能收纳系统 · 模块化全链路架构框架{" "}
          <a href="http://127.0.0.1:8000/docs" target="_blank" rel="noreferrer">
            查看交互式 OpenAPI 文档 ↗
          </a>
        </footer>
      </main>
    </>
  );
}

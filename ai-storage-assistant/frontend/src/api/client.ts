import type { components } from "./schema";

export type Scene = components["schemas"]["Scene"];
export type Item = components["schemas"]["Item"];
export type Placement = components["schemas"]["Placement"];
export type Plan = components["schemas"]["Plan"];
export type MoveStep = components["schemas"]["MoveStep"];
export type PreferenceRule = components["schemas"]["PreferenceRule"];
export type RuleConflict = components["schemas"]["RuleConflict"];
export type RuleDraftRequest = components["schemas"]["RuleDraftRequest"];
export type RuleDraftResponse = components["schemas"]["RuleDraftResponse"];
export type PerceptionCandidate = components["schemas"]["PerceptionCandidate"];
export type PerceptionCandidateResponse =
  components["schemas"]["PerceptionCandidateResponse"];
export type StructureRequest = components["schemas"]["StructureRequest"];
export type SceneSummary = components["schemas"]["SceneSummary"];
export type SceneLibrary = components["schemas"]["SceneLibrary"];
export type CreateSceneResponse = components["schemas"]["CreateSceneResponse"];
export type PlanMode = "access_first" | "min_move";
export type PlanAlgorithm = "greedy-shelf-v1" | "cpsat-interface-v1";

export type InventoryEvent = {
  request_id: string;
  operation: {
    route?: string;
    action?: string;
    item_id?: string;
    scene_id?: string;
  };
  created_at: string;
};

export async function request<T>(
  path: string,
  body?: unknown,
  method = "POST",
): Promise<T> {
  const response = await fetch(`/api${path}`, {
    method: body === undefined ? "GET" : method,
    headers: body === undefined ? {} : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
    signal: AbortSignal.timeout(15000),
  });
  if (!response.ok) {
    const error = await response.json().catch(() => null);
    throw new Error(
      typeof error?.detail === "string"
        ? error.detail
        : `请求失败（${response.status}）`,
    );
  }
  return response.json() as Promise<T>;
}

export const api = {
  scene: () => request<Scene>("/scene"),
  library: () => request<SceneLibrary>("/scenes"),
  events: () => request<InventoryEvent[]>("/inventory/events"),
  plan: (
    version: number,
    mode: PlanMode = "access_first",
    algorithm: PlanAlgorithm = "greedy-shelf-v1",
  ) =>
    request<Plan>("/plans", {
      expected_version: version,
      mode,
      algorithm,
    }),
  createScene: (body: StructureRequest) =>
    request<CreateSceneResponse>("/scenes", body),
  activate: (sceneId: string, version: number) =>
    request<Scene>("/scenes/activate", {
      scene_id: sceneId,
      request_id: crypto.randomUUID(),
      expected_version: version,
    }),
  inventory: (item: Item, version: number) =>
    request<Scene>("/inventory/events", {
      request_id: crypto.randomUUID(),
      expected_version: version,
      item_id: item.id,
      action: item.status === "stored" ? "take" : "return",
    }),
  lock: (item: Item, version: number) =>
    request<Scene>(
      `/items/${item.id}/movable`,
      {
        request_id: crypto.randomUUID(),
        expected_version: version,
        movable: !item.movable,
      },
      "PATCH",
    ),
  updateAttributes: (
    itemId: string,
    version: number,
    patch: {
      usage_freq?: "high" | "medium" | "low";
      clearance_above_mm?: number;
      measurement_source?: "synthetic" | "manual" | "sensor" | "visual_est";
    },
  ) =>
    request<Scene>(
      `/items/${itemId}/attributes`,
      {
        request_id: crypto.randomUUID(),
        expected_version: version,
        ...patch,
      },
      "PATCH",
    ),
  createItem: (
    version: number,
    cand: PerceptionCandidate,
  ) =>
    request<Scene>("/items", {
      request_id: crypto.randomUUID(),
      expected_version: version,
      id: cand.candidate_id,
      name: cand.name,
      category: cand.suggested_category,
      size: cand.size,
      placement: cand.suggested_placement,
      movable: cand.movable,
      allow_rotation: true,
      usage_freq: cand.usage_freq,
      clearance_above_mm: cand.clearance_above_mm,
      measurement_source: cand.measurement_source,
      category_source: "llm_draft",
    }),
  inferRulesDraft: (body: RuleDraftRequest) =>
    request<RuleDraftResponse>("/rules/infer-draft", body),
  confirmRules: (version: number, rules: PreferenceRule[]) =>
    request<Scene>("/rules/confirm", {
      request_id: crypto.randomUUID(),
      expected_version: version,
      rules,
      sync_item_attributes: true,
    }),
  simulateCandidates: (
    preset: "desk_three_items" | "supplement_stationery" = "desk_three_items",
    calibrationEdgeMm = 210,
  ) =>
    request<PerceptionCandidateResponse>("/perception/simulate-candidates", {
      preset,
      calibration_edge_mm: calibrationEdgeMm,
    }),
  apply: (plan: Plan, version: number) =>
    request<Scene>(`/plans/${plan.id}/apply`, {
      request_id: crypto.randomUUID(),
      expected_version: version,
      execution_confirmed: true,
    }),
};

/**
 * {{包}}：实体类型与入参校验（模板锁 {{模板锁}}）。
 *
 * 由 NLZ 说明书展开生成，不要手改 —— 改说明书或模板后重新展开。
 * 说明书里的 int/str/bool/float 在这里落成同名 TS 类型别名，字段行直接复用这些名字。
 * 语义对齐 py/pydantic 栈：没有默认值的字段是必填（缺了 422），写了 = 值 的字段在 POST 时补默认值。
 */

export type int = number;
export type str = string;
export type bool = boolean;
export type float = number;

/** 语言中立的字段类型（说明书里的 kind）。 */
export type Kind = "int" | "str" | "bool" | "float";

/** 请求体：JSON 反序列化后的对象，键是字段名。 */
export type Payload = Record<string, unknown>;

/** 校验失败：状态码 + 响应体，路由层原样返回。 */
export interface Rejection {
  status: number;
  body: { detail: string };
}

/** 一行记录：字段名 → 值，外加自增的 id。 */
export type Row = Record<string, unknown>;

/** 字段缺失时的中性默认值：数字 0 / 布尔 false / 字符串 ""（store 的兜底）。 */
export function kindDefault(kind: Kind): number | string | boolean {
  if (kind === "int" || kind === "float") return 0;
  if (kind === "bool") return false;
  return "";
}

/** 说明书 kind → typeof 的期望值，用于入参类型校验。 */
export function typeOfKind(kind: Kind): "number" | "string" | "boolean" {
  if (kind === "int" || kind === "float") return "number";
  if (kind === "bool") return "boolean";
  return "string";
}

{{#entities}}
/** 实体 {{ident}}：路由 {{route}}（表 {{table}}）。 */
export interface {{ident}} {
{{#fields}}  {{name}}: {{kind}};
{{/fields}}  id: number;
}

/** {{ident}} 的可写字段（id 由存储层自增，不在里面）。 */
export const {{ident}}_FIELDS = {{fields_list}} as const;

/** {{ident}} 的字段类型表：默认值与类型校验都靠它。 */
export const {{ident}}_KINDS: Record<string, Kind> = {
{{#fields}}  "{{name}}": "{{kind}}",
{{/fields}}};

/**
 * {{ident}} 的默认值条目：[字段名, 默认值]。
 * 没有默认值的字段只有一项（尾逗号让它仍是合法数组），运行时按 length === 2 过滤。
 */
const {{ident}}_DEFAULT_ENTRIES: readonly (readonly unknown[])[] = [
{{#fields}}  ["{{name}}", {{default_value_json}}],
{{/fields}}];

/** {{ident}} 的字段默认值表：只有说明书里写了 = 值 的字段才在里面。 */
export const {{ident}}_DEFAULTS: ReadonlyMap<string, unknown> = new Map(
  {{ident}}_DEFAULT_ENTRIES.flatMap((entry) =>
    entry.length === 2 ? [[String(entry[0]), entry[1]] as const] : [],
  ),
);

/** {{ident}} 的必填字段：没有默认值的可写字段（id 除外），缺了就是 422。 */
export const {{ident}}_REQUIRED: readonly string[] = {{ident}}_FIELDS.filter(
  (name) => !{{ident}}_DEFAULTS.has(name),
);

/** 把说明书的默认值补进请求体（POST 用；PATCH 不补，等价于 pydantic 的 exclude_unset）。 */
export function withDefaults_{{ident}}(payload: Payload): Payload {
  const filled: Payload = { ...payload };
  for (const [name, value] of {{ident}}_DEFAULTS) {
    if (!(name in filled)) filled[name] = value;
  }
  return filled;
}

/** {{ident}} 的校验：必填缺失 / 类型不符 → 422，规则（空字符串）→ 说明书给的状态码。 */
export function check_{{ident}}(payload: Payload): Rejection | null {
  for (const name of {{ident}}_REQUIRED) {
    if (!(name in payload)) {
      return { status: 422, body: { detail: `缺少必填字段 ${name}` } };
    }
  }
  for (const name of {{ident}}_FIELDS) {
    if (!(name in payload)) continue;
    const kind = {{ident}}_KINDS[name];
    if (kind === undefined) continue;
    if (typeof payload[name] !== typeOfKind(kind)) {
      return { status: 422, body: { detail: `字段 ${name} 需要 ${kind} 类型的值` } };
    }
  }
{{#rules}}  if (typeof payload["{{field}}"] === "string" && payload["{{field}}"].trim() === "") {
    return { status: {{status}}, body: { detail: {{message_json}} } };
  }
{{/rules}}
  return null;
}

{{/entities}}

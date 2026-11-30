// {{包}}：数据模型层。由 NLZ 展开生成（模板锁 {{模板锁}}），不要手改。
//
// 每个实体一段：路由 / 表名 / 可写字段 / 字段默认值 / 规则文案。
// 字段 kind 用语言中立的 int/str/bool/float，默认值与类型校验都在这一层。

export const ENTITIES = {
{{#entities}}
  [{{route_json}}]: {
    ident: "{{ident}}",
    table: "{{table}}",
    route: {{route_json}},
    missingMessage: {{missing_message_json}},
    fields: {{fields_list}},
    defaults: Object.create(null),
    kinds: Object.create(null),
    rules: [
{{#rules}}      { field: "{{field}}", status: {{status}}, message: {{message_json}} },
{{/rules}}    ],
  },
{{/entities}}
};

// 默认值用「helper 调用」生成：该占位符就是裸 JSON 值，没有默认值时实参为空，
// 行尾的尾逗号不产生第三个实参，靠 arguments.length 判断「这个字段到底有没有默认值」。
{{#entities}}
{
  const spec = ENTITIES[{{route_json}}];
{{#fields}}  setDefault(spec, "{{name}}", {{default_value_json}});
  spec.kinds["{{name}}"] = "{{kind}}";
{{/fields}}
}
{{/entities}}

// 每个字段都生成一行；没有默认值的那行实际只有 2 个实参，跳过即可。
function setDefault(spec, name, value) {
  if (arguments.length > 2) spec.defaults[name] = value;
}

const TYPE_CHECKS = {
  int: (value) => Number.isInteger(value),
  float: (value) => typeof value === "number" && Number.isFinite(value),
  bool: (value) => typeof value === "boolean",
  str: (value) => typeof value === "string",
};

// POST 时补齐缺省字段（PATCH 不补，保持「只改传进来的字段」语义）。
export function applyDefaults(spec, payload) {
  const result = { ...payload };
  for (const name of Object.keys(spec.defaults)) {
    if (!Object.hasOwn(result, name)) result[name] = spec.defaults[name];
  }
  return result;
}

// 返回第一条类型错误消息，没有就返回 null；只校验请求里真的带了的字段。
export function findTypeError(spec, payload) {
  for (const name of Object.keys(spec.kinds)) {
    if (!Object.hasOwn(payload, name)) continue;
    const kind = spec.kinds[name];
    const check = TYPE_CHECKS[kind];
    if (!check) return `字段 ${name} 的类型不受支持：${kind}`;
    if (!check(payload[name])) return `字段 ${name} 的类型应为 ${kind}`;
  }
  return null;
}

// 必填 = 没有默认值的可写字段（id 是自增主键，不在 fields 里）。
// 缺必填字段按 pydantic 的语义走 422，而不是落到规则校验的 4xx。
export function findMissingRequired(spec, payload) {
  for (const name of spec.fields) {
    if (Object.hasOwn(spec.defaults, name)) continue;
    if (!Object.hasOwn(payload, name)) return name;
  }
  return null;
}

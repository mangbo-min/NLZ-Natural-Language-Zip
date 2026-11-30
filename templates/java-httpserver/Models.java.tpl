// {{包}}：实体元数据（模板锁 {{模板锁}}）。由 NLZ 展开生成，不要手改。
package nlz;

/**
 * 每个实体一张静态表：路由 / 表名 / 可写字段 / 默认值 / 规则 / 404 文案。
 *
 * <p>这里**不生成任何用实体名或字段名拼出来的 Java 标识符**：中文实体名、中文字段名
 * 只作为字符串常量出现，字段在存储层以 Java 字符串为键。因此说明书里的中文名不会
 * 参与类名/方法名/变量名，产物对任意 Unicode 名字都能编译。
 */
public final class Models {
    private Models() {
    }

    /** 一个实体的静态元数据。 */
    public static final class Entity {
        /** 实体名（可能是中文，只用于文案与排错）。 */
        public final String name;
        /** 路由前缀，例如 /tasks。 */
        public final String route;
        /** 存储表名（由路由归一而来，ASCII）。 */
        public final String table;
        /** 404 文案（来自说明书的「错误语言」与实体名）。 */
        public final String missing;
        /** 可写字段名（id 由模板固定为自增主键，不在这里）。 */
        public final String[] fields;
        /** 字段默认值；数组为空表示该字段没有默认值，运行时跳过。 */
        public final Default[] defaults;
        /** 「字段为空 -> 4xx 消息」规则。 */
        public final Rule[] rules;

        Entity(
                String name,
                String route,
                String table,
                String missing,
                String[] fields,
                Default[] defaults,
                Rule[] rules) {
            this.name = name;
            this.route = route;
            this.table = table;
            this.missing = missing;
            this.fields = fields;
            this.defaults = defaults;
            this.rules = rules;
        }
    }

    /** 一个字段的默认值：fallback 是空数组 = 该字段没有默认值，插入时跳过。 */
    public static final class Default {
        public final String field;
        /** 包的默认值，例如 false / 0 / "待办"；空数组表示没有默认值。 */
        public final Object[] fallback;

        Default(String field, Object[] fallback) {
            this.field = field;
            this.fallback = fallback;
        }
    }

    /** 一条校验规则：字段为空时返回 status + message。 */
    public static final class Rule {
        public final String field;
        public final int status;
        public final String message;

        Rule(String field, int status, String message) {
            this.field = field;
            this.status = status;
            this.message = message;
        }
    }

    /** 全部实体，按说明书里声明的顺序。 */
    public static final Entity[] ENTITIES = new Entity[] {
{{#entities}}        new Entity(
                "{{name}}",
                {{route_json}},
                "{{table}}",
                {{missing_message_json}},
                new String[] {
{{#fields}}                    "{{name}}",
{{/fields}}                },
                new Default[] {
{{#fields}}                    new Default("{{name}}", new Object[] {{{default_value_json}}}),
{{/fields}}                },
                new Rule[] {
{{#rules}}                    new Rule("{{field}}", {{status}}, {{message_json}}),
{{/rules}}                }),
{{/entities}}    };
}

// {{包}}：接口验收用例（模板锁 {{模板锁}}）。由 NLZ 的 测试 语句逐条生成，一条语句一个断言。
package nlz;

/**
 * 不用 JUnit：main 里按说明书里的顺序逐条断言 {@code Routes.handle(...).status}，
 * 任何一条不符就打印明细并以退出码 1 结束（门禁 {@code java -cp out nlz.ApiTest} 直接看退出码）。
 *
 * <p>用例共享同一个进程内存储（NLZ 语言没有 setup 语法），所以 `DELETE /x/1` 这类用例
 * 依赖前面已经创建的记录；顺序就是说明书里的书写顺序。
 */
public final class ApiTest {
    private static int cases;
    private static int failures;

    private ApiTest() {
    }

    public static void main(String[] args) {
{{#entities}}{{#tests}}
        // 用例 期望 {{status}}：{{method}} {{path}}
        check({{status}}, "{{method}}", "{{path}}", """
{{body_json}}""");
{{/tests}}{{/entities}}
        if (failures > 0) {
            System.out.println("FAIL: " + failures + " / " + cases + " 个用例失败");
            System.exit(1);
        }
        System.out.println("ok: " + cases + " 个用例全部通过");
    }

    private static void check(int expected, String method, String path, String body) {
        cases++;
        Routes.Result result = Routes.handle(method, path, body);
        if (result.status != expected) {
            failures++;
            System.out.println(
                    "case " + cases + " FAIL: " + method + " " + path
                            + "（期望 " + expected + "，实际 " + result.status
                            + "，响应体 " + result.body + "）");
            return;
        }
        System.out.println("case " + cases + " ok: " + method + " " + path + " -> " + result.status);
    }
}

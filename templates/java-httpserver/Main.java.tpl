// {{包}}：HTTP 入口（模板锁 {{模板锁}}）。由 NLZ 展开生成，不要手改。
package nlz;

import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.Executors;

/**
 * JDK 自带的 {@code com.sun.net.httpserver} 起的真实 HTTP 服务（零第三方依赖、无 Maven/Gradle）。
 *
 * <p>用法：{@code java -cp out nlz.Main 127.0.0.1:8080}；只写端口也可以（默认 127.0.0.1）。
 * 请求行/头由 JDK 解析，body 交给 {@link Routes#handle}，服务不持有任何状态。
 */
public final class Main {
    private Main() {
    }

    public static void main(String[] args) throws IOException {
        String address = args.length > 0 && !args[0].isBlank() ? args[0].trim() : "127.0.0.1:8080";
        String host = "127.0.0.1";
        String portText = address;
        int colon = address.lastIndexOf(':');
        if (colon > 0) {
            host = address.substring(0, colon);
            portText = address.substring(colon + 1);
        }
        int port;
        try {
            port = Integer.parseInt(portText);
        } catch (NumberFormatException badPort) {
            throw new IllegalArgumentException("端口不合法：" + address, badPort);
        }
        HttpServer server = HttpServer.create(new InetSocketAddress(host, port), 0);
        server.createContext("/", Main::serve);
        server.setExecutor(Executors.newFixedThreadPool(8));
        server.start();
        System.err.println("listening on http://" + host + ":" + port);
    }

    private static void serve(HttpExchange exchange) throws IOException {
        try {
            String method = exchange.getRequestMethod();
            String target = exchange.getRequestURI().toString();
            String body;
            try (InputStream input = exchange.getRequestBody()) {
                body = new String(input.readAllBytes(), StandardCharsets.UTF_8);
            }
            Routes.Result result = Routes.handle(method, target, body);
            if (result.status == 204) {
                exchange.sendResponseHeaders(204, -1);
                return;
            }
            byte[] payload = result.body.getBytes(StandardCharsets.UTF_8);
            exchange.getResponseHeaders().set("Content-Type", "application/json; charset=utf-8");
            exchange.sendResponseHeaders(result.status, payload.length);
            try (OutputStream output = exchange.getResponseBody()) {
                output.write(payload);
            }
        } catch (RuntimeException failure) {
            byte[] payload = "{\"detail\":\"internal error\"}".getBytes(StandardCharsets.UTF_8);
            exchange.getResponseHeaders().set("Content-Type", "application/json; charset=utf-8");
            exchange.sendResponseHeaders(500, payload.length);
            try (OutputStream output = exchange.getResponseBody()) {
                output.write(payload);
            }
        } finally {
            exchange.close();
        }
    }
}

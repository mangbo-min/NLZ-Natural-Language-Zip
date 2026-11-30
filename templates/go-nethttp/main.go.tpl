// {{包}}：HTTP 入口（模板锁 {{模板锁}}）。由 NLZ 展开生成，不要手改。
//
// 用标准库 net/http 起真实服务，请求体交给 routes.go 的 Handle。
// 用法：go run . 127.0.0.1:8080（也认环境变量 NLZ_ADDR）。
package main

import (
	"fmt"
	"io"
	"net/http"
	"os"
)

// defaultAddr 是没给地址时的监听地址。
const defaultAddr = "127.0.0.1:8080"

func main() {
	addr := defaultAddr
	if fromEnv := os.Getenv("NLZ_ADDR"); fromEnv != "" {
		addr = fromEnv
	}
	if len(os.Args) > 1 && os.Args[1] != "" {
		addr = os.Args[1]
	}
	if err := Serve(addr); err != nil {
		fmt.Fprintln(os.Stderr, "server error:", err)
		os.Exit(1)
	}
}

// Serve 阻塞地跑 HTTP 服务；返回错误由 main 决定退出码。
func Serve(addr string) error {
	mux := http.NewServeMux()
	mux.HandleFunc("/", serveHTTP)
	server := &http.Server{Addr: addr, Handler: mux}
	fmt.Fprintln(os.Stderr, "listening on http://"+addr)
	return server.ListenAndServe()
}

// serveHTTP 把请求体整段读进来交给 Handle，再把状态码与响应体写回。
func serveHTTP(writer http.ResponseWriter, request *http.Request) {
	raw, err := io.ReadAll(io.LimitReader(request.Body, 1<<20))
	if err != nil {
		writeResponse(writer, 400, errorBody("读取请求体失败"))
		return
	}
	_ = request.Body.Close()
	status, payload := Handle(request.Method, request.URL.RequestURI(), string(raw))
	writeResponse(writer, status, payload)
}

// writeResponse 一次写完；204 不带 body（HTTP 规范要求）。
func writeResponse(writer http.ResponseWriter, status int, payload string) {
	writer.Header().Set("Content-Type", "application/json; charset=utf-8")
	writer.WriteHeader(status)
	if status == 204 || payload == "" {
		return
	}
	_, _ = io.WriteString(writer, payload)
}

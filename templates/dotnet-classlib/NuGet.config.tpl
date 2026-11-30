<!-- {{包}}：NuGet 源清空（模板锁 {{模板锁}}）。由 NLZ 展开生成，不要手改。 -->
<!-- 类库与测试宿主都零 PackageReference；restore 只用本机 SDK 自带的 targeting pack。 -->
<!-- 清空包源让「门禁离线、绝不下载包」成为结构约束，而不是口头承诺。 -->
<!-- 本文件在产物根目录，tests/ 子目录的项目同样会继承它（NuGet 向上查找配置）。 -->
<configuration>
  <packageSources>
    <clear />
  </packageSources>
</configuration>

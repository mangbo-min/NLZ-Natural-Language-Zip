<!-- {{包}}：.NET 8 零依赖项目（模板锁 {{模板锁}}）。由 NLZ 展开生成，不要手改。 -->
<Project Sdk="Microsoft.NET.Sdk">
  <!-- 不生成 apphost：统一用 `dotnet App.dll` / `dotnet exec App.dll` 启动， -->
  <!-- 宿主进程是 D:/tools/dotnet/dotnet.exe，不受「工作区里的 exe」类沙箱限制。 -->
  <PropertyGroup>
    <OutputType>Exe</OutputType>
    <TargetFramework>net8.0</TargetFramework>
    <Nullable>enable</Nullable>
    <ImplicitUsings>enable</ImplicitUsings>
    <AssemblyName>App</AssemblyName>
    <RootNamespace>NlzApp</RootNamespace>
    <UseAppHost>false</UseAppHost>
    <InvariantGlobalization>true</InvariantGlobalization>
    <GenerateDocumentationFile>false</GenerateDocumentationFile>
    <EnableNETAnalyzers>false</EnableNETAnalyzers>
  </PropertyGroup>
  <!-- 门禁最后一步：删光 bin/obj，产物目录只剩模板展开的源文件（audit 与确定性都靠它）。 -->
  <Target Name="NlzClean">
    <RemoveDir Directories="bin;obj" />
  </Target>
</Project>

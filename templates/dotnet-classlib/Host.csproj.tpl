<!-- {{包}}：测试宿主（console）项目（模板锁 {{模板锁}}）。由 NLZ 展开生成，不要手改。 -->
<!-- 不是测试框架、零 NuGet：一个普通 console 程序，用 ProjectReference 引用类库项目。 -->
<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <OutputType>Exe</OutputType>
    <TargetFramework>net8.0</TargetFramework>
    <Nullable>enable</Nullable>
    <ImplicitUsings>enable</ImplicitUsings>
    <AssemblyName>Host</AssemblyName>
    <RootNamespace>NlzHost</RootNamespace>
    <!-- 不生成 apphost：宿主统一用 `dotnet exec tests/bin/Debug/net8.0/Host.dll` 启动。 -->
    <UseAppHost>false</UseAppHost>
    <InvariantGlobalization>true</InvariantGlobalization>
    <EnableNETAnalyzers>false</EnableNETAnalyzers>
  </PropertyGroup>
  <ItemGroup>
    <!-- 唯一的项目引用：类库（产物 App.dll）。没有 PackageReference。 -->
    <ProjectReference Include="../Nlz.csproj" />
  </ItemGroup>
</Project>

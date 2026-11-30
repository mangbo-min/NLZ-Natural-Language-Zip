<!-- {{包}}：.NET 8 类库（classlib DLL）项目（模板锁 {{模板锁}}）。由 NLZ 展开生成，不要手改。 -->
<Project Sdk="Microsoft.NET.Sdk">
  <!-- OutputType=Library：产物是 App.dll，不是可执行程序；没有 Main、不监听端口。 -->
  <PropertyGroup>
    <OutputType>Library</OutputType>
    <TargetFramework>net8.0</TargetFramework>
    <Nullable>enable</Nullable>
    <ImplicitUsings>enable</ImplicitUsings>
    <AssemblyName>App</AssemblyName>
    <RootNamespace>Nlz.Plugin</RootNamespace>
    <UseAppHost>false</UseAppHost>
    <InvariantGlobalization>true</InvariantGlobalization>
    <GenerateDocumentationFile>false</GenerateDocumentationFile>
    <EnableNETAnalyzers>false</EnableNETAnalyzers>
  </PropertyGroup>
  <!-- 显式列编译项：默认 glob 会把 tests/ 下的宿主源码（以及 tests/obj 里的生成文件）
       一起吞进类库，类库和宿主就变成了同一份编译单元。这里只收根目录的四个模块。 -->
  <PropertyGroup>
    <EnableDefaultCompileItems>false</EnableDefaultCompileItems>
  </PropertyGroup>
  <ItemGroup>
    <Compile Include="Models.cs" />
    <Compile Include="Json.cs" />
    <Compile Include="Store.cs" />
    <Compile Include="Routes.cs" />
  </ItemGroup>
  <!-- 零 NuGet：没有任何 PackageReference，NuGet.config 还把包源清空（见该文件）。 -->
  <!-- 门禁最后一步：删光 bin/obj（含 tests/ 里的），产物目录只剩模板展开的源文件。 -->
  <Target Name="NlzClean">
    <RemoveDir Directories="bin;obj;tests/bin;tests/obj" />
  </Target>
</Project>

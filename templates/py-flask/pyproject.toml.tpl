# 由 NLZ 展开生成（模板锁 {{模板锁}}）

[project]
name = "{{包}}"
version = "0.1.0"
requires-python = ">=3.11"
dependencies = ["flask>=3.0"]

[tool.pytest.ini_options]
pythonpath = ["."]
testpaths = ["tests"]

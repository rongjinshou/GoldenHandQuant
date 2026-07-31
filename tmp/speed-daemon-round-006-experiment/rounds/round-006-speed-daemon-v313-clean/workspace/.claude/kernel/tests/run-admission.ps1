$ErrorActionPreference = "Stop"
$env:PYTHONDONTWRITEBYTECODE = "1"
python .\.claude\kernel\scripts\build_toolkit_manifest.py verify
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
python -m unittest discover -s .\.claude\kernel\tests -p "test_*.py" -v
exit $LASTEXITCODE

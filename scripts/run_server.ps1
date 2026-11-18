$ErrorActionPreference = "Stop"
Set-Location "C:\Apps\Opsis"
& "C:\Apps\Opsis\.venv\Scripts\python.exe" -m uvicorn opsis.server:app_factory --factory --host 127.0.0.1 --port 8791 1>> "C:\Users\corte\AppData\Local\Opsis\server.log" 2>> "C:\Users\corte\AppData\Local\Opsis\server.err.log"

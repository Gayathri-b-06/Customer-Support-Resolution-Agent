# Local mock services

Run the app from the repository root with the shared virtual environment:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir mock_services --host 127.0.0.1 --port 8100
```

The admin behavior and reset routes have no user authentication. They accept requests only when the client address is a loopback address, and the server must stay bound to `127.0.0.1`. Do not expose this mock app on a network interface. Phase 6 Docker deployment needs an explicit setting for this local-only control boundary.

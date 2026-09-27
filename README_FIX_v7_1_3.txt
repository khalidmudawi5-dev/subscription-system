DS v7.1.3 - Background startup stabilization

What changed:
- DS now binds port 5088 immediately; SQL schema checks continue in a background thread.
- /healthz is a web-server liveness check.
- /readyz checks SQL Server separately.
- Restart no longer waits 90 seconds for database initialization before deciding the web server is alive.
- Restart uses netstat/taskkill to avoid PowerShell pipe escaping issues.
- Detailed startup log: data\logs\ds_startup.log

Install:
1. Copy these files over the project.
2. Run RESTART_DS_BACKGROUND.bat.
3. Expected: Health HTTP: 200.
4. Database readiness may become READY a little later if schema initialization is still running.

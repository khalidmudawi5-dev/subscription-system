DS Background Startup Fix v7.1.2

Fixes PowerShell parser error in RESTART_DS_BACKGROUND.bat caused by escaped pipe characters (^|).

Install:
1. Copy these files into C:\Subscription System\Subscription System
2. Close any currently-running restart/install CMD window.
3. Run RESTART_DS_BACKGROUND.bat.
4. Expected result: Health HTTP: 200 and SUCCESS.

Autostart is already installed if DS_Production.lnk exists in the Startup folder; you do not need to rerun INSTALL unless you want to recreate it.

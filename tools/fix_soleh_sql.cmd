@echo off
rem Run AS ADMINISTRATOR on the Soleh SQL PC (DESKTOP-F1N473V, instance DATABASE_SOLE).
rem 1) SQL Server on fixed TCP port 1433 instead of the dynamic 49703   2) firewall open for SQL + SQL Browser + ping
rem The SQL service restarts once (a few seconds): close programs using the database first.
net session >nul 2>&1 || (echo Please right-click this file and choose "Run as administrator". & pause & exit /b 1)

set K=HKLM\SOFTWARE\Microsoft\Microsoft SQL Server\MSSQL17.DATABASE_SOLE\MSSQLServer\SuperSocketNetLib\Tcp
echo [1/4] Fixed port 1433 for DATABASE_SOLE
reg add "%K%" /v Enabled /t REG_DWORD /d 1 /f
reg add "%K%\IPAll" /v TcpPort /t REG_SZ /d 1433 /f
reg add "%K%\IPAll" /v TcpDynamicPorts /t REG_SZ /d "" /f

echo [2/4] Firewall: SQL 1433, SQL Browser 1434, ping - from the PMS MANAGER PC and this network only
set FROM=192.168.138.115,10.181.35.80,LocalSubnet
netsh advfirewall firewall delete rule name="PMS MANAGER - SQL DATABASE_SOLE" >nul 2>&1
netsh advfirewall firewall delete rule name="PMS MANAGER - SQL Browser" >nul 2>&1
netsh advfirewall firewall delete rule name="PMS MANAGER - ping" >nul 2>&1
netsh advfirewall firewall add rule name="PMS MANAGER - SQL DATABASE_SOLE" dir=in action=allow protocol=TCP localport=1433 remoteip=%FROM% profile=any
netsh advfirewall firewall add rule name="PMS MANAGER - SQL Browser" dir=in action=allow protocol=UDP localport=1434 remoteip=%FROM% profile=any
netsh advfirewall firewall add rule name="PMS MANAGER - ping" dir=in action=allow protocol=icmpv4:8,any remoteip=%FROM% profile=any

echo [3/4] Restarting SQL Server DATABASE_SOLE
net stop "MSSQL$DATABASE_SOLE" /y
net start "MSSQL$DATABASE_SOLE"
net start "SQLAgent$DATABASE_SOLE" >nul 2>&1

echo [4/4] Check: SQL should now listen on 1433
netstat -ano | findstr ":1433 " | findstr LISTENING || echo   NOT listening on 1433 - send me this window.
echo.
echo Done. Connect to:  172.17.85.61\DATABASE_SOLE   or   172.17.85.61,1433
pause

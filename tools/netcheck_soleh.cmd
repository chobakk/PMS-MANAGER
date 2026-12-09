@echo off
rem Run on the Soleh SQL PC (DESKTOP-F1N473V). Writes pms_netcheck.txt on the desktop: send that file back.
set OUT=%USERPROFILE%\Desktop\pms_netcheck.txt
(
echo ===== PC
hostname
whoami
echo ===== IP addresses and gateways
ipconfig | findstr /i "IPv4 Gateway Subnet adapter"
echo ===== can we reach the PMS MANAGER PC (PPC-DAVOODI / 192.168.138.115 / 10.181.35.80)?
nslookup PPC-DAVOODI.ARUP.LOCAL
ping -n 2 -w 1500 PPC-DAVOODI.ARUP.LOCAL
ping -n 2 -w 1500 PPC-DAVOODI
ping -n 2 -w 1500 192.168.138.115
ping -n 2 -w 1500 10.181.35.80
tracert -d -h 8 -w 800 192.168.138.115
echo ===== SQL Server services
sc query "MSSQL$DATABASE_SOLE"
sc query SQLBrowser
echo ===== SQL Server TCP port settings
reg query "HKLM\SOFTWARE\Microsoft\Microsoft SQL Server" /s /f "TcpPort" /e
reg query "HKLM\SOFTWARE\Microsoft\Microsoft SQL Server" /s /f "TcpDynamicPorts" /e
reg query "HKLM\SOFTWARE\Microsoft\Microsoft SQL Server" /s /f "Enabled" /e | findstr /i "Tcp Enabled"
echo ===== ports SQL Server listens on
tasklist /fi "imagename eq sqlservr.exe"
netstat -ano | findstr LISTENING
echo ===== firewall
netsh advfirewall show allprofiles state
netsh advfirewall firewall show rule name=all dir=in | findstr /i "sql 1433 1434"
) > "%OUT%" 2>&1
echo Done. Send this file back: %OUT%
pause

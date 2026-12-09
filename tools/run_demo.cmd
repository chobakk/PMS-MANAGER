@echo off
rem Start PMS MANAGER on the demo database PPC_Soleh_Demo (made by make_demo_db.py) instead of PPC_Soleh.
set PMS_DB_SUFFIX=_Demo
start "" "%~dp0..\dist\PMS MANAGER.exe"

@echo off
chcp 65001 >nul
rem Dvoklik: postavi WHATSAPP_APP_SECRET na bravel-agent (unos nevidljiv, prvo provjera kod Mete)
python "%~dp0postavi_wa_app_secret.py"
